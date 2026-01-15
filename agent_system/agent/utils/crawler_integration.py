"""
Crawler Integration - Connect Agent to AI News Pipeline

This module:
1. Triggers run_pipeline.sh to fetch latest AI news
2. Monitors vector store updates
3. Provides status of knowledge base freshness
4. Integrates crawler with agent workflows
"""

import subprocess
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from loguru import logger


class CrawlerIntegration:
    """Manages integration with AI news crawler pipeline."""
    
    def __init__(
        self,
        pipeline_script_path: str = "../../../run_pipeline.sh",
        vector_store_path: str = "data/vector_stores",
        max_update_age_hours: int = 24
    ):
        """
        Initialize CrawlerIntegration.
        
        Args:
            pipeline_script_path: Path to run_pipeline.sh script (relative to agent dir)
            vector_store_path: Path to vector stores directory
            max_update_age_hours: Max hours before knowledge is considered stale
        """
        # Resolve paths relative to this file
        agent_dir = Path(__file__).resolve().parent.parent
        sme_dir = agent_dir.parent
        project_root = sme_dir.parent
        
        self.pipeline_script = project_root / pipeline_script_path.lstrip("../")
        self.vector_store_path = project_root / vector_store_path
        self.max_update_age_hours = max_update_age_hours
        
        # State tracking
        self.last_update_time: Optional[datetime] = None
        self.update_in_progress = False
        self.crawler_pid: Optional[int] = None
        
        logger.info(f"CrawlerIntegration initialized (pipeline={self.pipeline_script})")
    
    def is_pipeline_available(self) -> bool:
        """
        Check if the pipeline script is available.
        
        Returns:
            True if pipeline script exists and is executable
        """
        if not self.pipeline_script.exists():
            logger.warning(f"Pipeline script not found: {self.pipeline_script}")
            return False
        
        if not os.access(self.pipeline_script, os.X_OK):
            logger.warning(f"Pipeline script not executable: {self.pipeline_script}")
            return False
        
        return True
    
    def get_vector_store_age(self) -> Optional[timedelta]:
        """
        Get age of vector store (time since last update).
        
        Returns:
            timedelta of age or None if vector store doesn't exist
        """
        primary_vs_path = self.vector_store_path / "primary_vs"
        
        if not primary_vs_path.exists():
            logger.warning(f"Vector store not found: {primary_vs_path}")
            return None
        
        # Get modification time of index file
        index_file = primary_vs_path / "index.faiss"
        if not index_file.exists():
            return None
        
        mtime = index_file.stat().st_mtime
        last_modified = datetime.fromtimestamp(mtime)
        age = datetime.now() - last_modified
        
        return age
    
    def is_knowledge_stale(self) -> bool:
        """
        Check if knowledge base needs updating.
        
        Returns:
            True if knowledge is stale (older than max_update_age_hours)
        """
        age = self.get_vector_store_age()
        
        if age is None:
            logger.warning("Cannot determine vector store age")
            return True
        
        is_stale = age.total_seconds() / 3600 > self.max_update_age_hours
        
        if is_stale:
            logger.info(f"Knowledge base is stale (age={age.total_seconds()/3600:.1f}h)")
        
        return is_stale
    
    def trigger_update(self, mode: str = "once", wait: bool = False) -> Dict[str, Any]:
        """
        Trigger knowledge base update via pipeline.
        
        Args:
            mode: Pipeline mode ('once', 'start', 'start-fast', 'start-test')
            wait: If True, wait for update to complete
        
        Returns:
            Dictionary with update status
        """
        if not self.is_pipeline_available():
            return {
                "status": "error",
                "message": "Pipeline script not available",
                "pipeline_path": str(self.pipeline_script)
            }
        
        if self.update_in_progress:
            return {
                "status": "in_progress",
                "message": "Update already in progress",
                "started_at": self.last_update_time.isoformat() if self.last_update_time else None
            }
        
        logger.info(f"Triggering knowledge base update (mode={mode})")
        self.update_in_progress = True
        self.last_update_time = datetime.now()
        
        try:
            # Run pipeline script
            result = subprocess.run(
                [str(self.pipeline_script), mode],
                cwd=str(self.pipeline_script.parent),
                capture_output=True,
                text=True,
                timeout=600 if wait else None  # 10 minute timeout if waiting
            )
            
            if result.returncode == 0:
                self.update_in_progress = False
                return {
                    "status": "success",
                    "message": f"Knowledge base update completed successfully (mode={mode})",
                    "output": result.stdout[-500:] if result.stdout else "",  # Last 500 chars
                    "started_at": self.last_update_time.isoformat()
                }
            else:
                self.update_in_progress = False
                return {
                    "status": "error",
                    "message": "Pipeline execution failed",
                    "error": result.stderr[-500:] if result.stderr else "",
                    "return_code": result.returncode
                }
        
        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "message": "Pipeline execution timed out (still running in background)",
                "started_at": self.last_update_time.isoformat()
            }
        
        except Exception as e:
            self.update_in_progress = False
            logger.error(f"Error triggering update: {e}")
            return {
                "status": "error",
                "message": f"Failed to trigger update: {e}"
            }
    
    def get_crawler_status(self) -> Dict[str, Any]:
        """
        Get current crawler status.
        
        Returns:
            Dictionary with crawler status information
        """
        # Check if crawler is running
        crawler_running = self._is_crawler_running()
        
        # Get vector store age
        vs_age = self.get_vector_store_age()
        
        # Get vector store stats
        vs_stats = self._get_vector_store_stats()
        
        return {
            "crawler_running": crawler_running,
            "update_in_progress": self.update_in_progress,
            "last_update": self.last_update_time.isoformat() if self.last_update_time else None,
            "vector_store_age_hours": vs_age.total_seconds() / 3600 if vs_age else None,
            "is_stale": self.is_knowledge_stale(),
            "vector_store_stats": vs_stats,
            "pipeline_available": self.is_pipeline_available()
        }
    
    def _is_crawler_running(self) -> bool:
        """
        Check if crawler daemon is currently running.
        
        Returns:
            True if crawler is running
        """
        try:
            # Check for crawler PID file
            pid_file = self.pipeline_script.parent / "crawler.pid"
            
            if not pid_file.exists():
                return False
            
            # Read PID
            with open(pid_file, 'r') as f:
                pid = int(f.read().strip())
            
            # Check if process is running
            try:
                os.kill(pid, 0)  # Doesn't actually kill, just checks if process exists
                return True
            except OSError:
                return False
        
        except Exception as e:
            logger.debug(f"Error checking crawler status: {e}")
            return False
    
    def _get_vector_store_stats(self) -> Dict[str, Any]:
        """
        Get vector store statistics.
        
        Returns:
            Dictionary with vector store stats
        """
        primary_vs_path = self.vector_store_path / "primary_vs"
        
        if not primary_vs_path.exists():
            return {"exists": False}
        
        try:
            # Get file sizes
            index_file = primary_vs_path / "index.faiss"
            if index_file.exists():
                index_size = index_file.stat().st_size
                index_modified = datetime.fromtimestamp(index_file.stat().st_mtime)
                
                return {
                    "exists": True,
                    "index_size_mb": index_size / (1024 * 1024),
                    "last_modified": index_modified.isoformat(),
                    "path": str(primary_vs_path)
                }
        
        except Exception as e:
            logger.debug(f"Error getting vector store stats: {e}")
        
        return {"exists": True, "error": "Could not read stats"}
    
    def auto_update_if_stale(self) -> Optional[Dict[str, Any]]:
        """
        Automatically trigger update if knowledge is stale.
        
        Returns:
            Update result dict or None if update not needed
        """
        if self.is_knowledge_stale():
            logger.info("Knowledge base is stale, triggering automatic update")
            return self.trigger_update(mode="once", wait=False)
        
        logger.debug("Knowledge base is fresh, no update needed")
        return None
    
    def start_daemon_crawler(self, interval_minutes: int = 60) -> Dict[str, Any]:
        """
        Start crawler in daemon mode with specified interval.
        
        Args:
            interval_minutes: Crawl interval in minutes
        
        Returns:
            Status dictionary
        """
        if not self.is_pipeline_available():
            return {
                "status": "error",
                "message": "Pipeline script not available"
            }
        
        if self._is_crawler_running():
            return {
                "status": "already_running",
                "message": "Crawler daemon is already running"
            }
        
        logger.info(f"Starting crawler daemon (interval={interval_minutes}min)")
        
        try:
            # Determine mode based on interval
            if interval_minutes <= 5:
                mode = "start-test"
            elif interval_minutes <= 30:
                mode = "start-fast"
            else:
                mode = "start"
            
            # Start in background
            subprocess.Popen(
                [str(self.pipeline_script), mode],
                cwd=str(self.pipeline_script.parent),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True
            )
            
            # Give it a moment to start
            time.sleep(2)
            
            if self._is_crawler_running():
                return {
                    "status": "success",
                    "message": f"Crawler daemon started (interval={interval_minutes}min, mode={mode})"
                }
            else:
                return {
                    "status": "error",
                    "message": "Crawler daemon failed to start"
                }
        
        except Exception as e:
            logger.error(f"Error starting daemon crawler: {e}")
            return {
                "status": "error",
                "message": f"Failed to start crawler: {e}"
            }
    
    def stop_daemon_crawler(self) -> Dict[str, Any]:
        """
        Stop crawler daemon.
        
        Returns:
            Status dictionary
        """
        if not self._is_crawler_running():
            return {
                "status": "not_running",
                "message": "Crawler daemon is not running"
            }
        
        logger.info("Stopping crawler daemon")
        
        try:
            result = subprocess.run(
                [str(self.pipeline_script), "stop"],
                cwd=str(self.pipeline_script.parent),
                capture_output=True,
                text=True,
                timeout=30
            )
            
            # Wait a moment and check status
            time.sleep(2)
            
            if not self._is_crawler_running():
                return {
                    "status": "success",
                    "message": "Crawler daemon stopped"
                }
            else:
                return {
                    "status": "error",
                    "message": "Crawler daemon may still be running"
                }
        
        except Exception as e:
            logger.error(f"Error stopping daemon crawler: {e}")
            return {
                "status": "error",
                "message": f"Failed to stop crawler: {e}"
            }


# Example usage and testing
if __name__ == "__main__":
    integration = CrawlerIntegration()
    
    print("=== Crawler Integration Status ===\n")
    
    # Get status
    status = integration.get_crawler_status()
    print("Status:")
    for key, value in status.items():
        print(f"  {key}: {value}")
    print()
    
    # Check if stale
    if integration.is_knowledge_stale():
        print("⚠️  Knowledge base is stale!")
        print("   Consider running: integration.trigger_update()")
    else:
        print("✓ Knowledge base is fresh")
