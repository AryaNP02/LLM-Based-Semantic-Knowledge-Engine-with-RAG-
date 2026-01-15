#!/usr/bin/env python3
"""
Interactive Chat Demo for Agent API

Simple terminal-based chat interface to interact with the agent.
Features:
- Asynchronous task queuing
- Real-time task status updates
- Per-user persona management
- Task output display as they complete

Usage:
    python chat_demo.py [--url http://localhost:8001] [--user USER_ID]
"""

import sys
import argparse
import requests
import json
import threading
import time
from datetime import datetime
from typing import Optional, Dict, List
from collections import OrderedDict


class TaskQueue:
    """Manages queued tasks and their statuses."""
    
    def __init__(self):
        self.tasks = OrderedDict()  # task_id -> task_info
        self.lock = threading.Lock()
        self.task_counter = 0
    
    def add_task(self, message: str, task_info: Dict) -> str:
        """Add a task to the queue."""
        with self.lock:
            self.task_counter += 1
            task_id = f"task_{self.task_counter:03d}"
            self.tasks[task_id] = {
                "id": task_id,
                "message": message,
                "status": "queued",
                "info": task_info,
                "result": None,
                "started_at": datetime.now().isoformat(),
                "completed_at": None
            }
            return task_id
    
    def update_task(self, task_id: str, status: str, result: Optional[Dict] = None):
        """Update task status and result."""
        with self.lock:
            if task_id in self.tasks:
                self.tasks[task_id]["status"] = status
                if result:
                    self.tasks[task_id]["result"] = result
                if status in ["completed", "failed"]:
                    self.tasks[task_id]["completed_at"] = datetime.now().isoformat()
    
    def get_pending_tasks(self) -> List[Dict]:
        """Get list of pending/processing tasks."""
        with self.lock:
            return [task for task in self.tasks.values() 
                    if task["status"] in ["queued", "processing"]]
    
    def get_completed_tasks(self) -> List[Dict]:
        """Get list of completed tasks."""
        with self.lock:
            return [task for task in self.tasks.values() 
                    if task["status"] == "completed"]
    
    def get_all_tasks(self) -> List[Dict]:
        """Get all tasks."""
        with self.lock:
            return list(self.tasks.values())
    
    def clear(self):
        """Clear all tasks."""
        with self.lock:
            self.tasks.clear()
            self.task_counter = 0


class ChatDemo:
    """Interactive chat client for agent API with async task management."""
    
    def __init__(self, api_url: str = "http://localhost:8001", user_id: str = "demo_user"):
        """
        Initialize chat demo.
        
        Args:
            api_url: Base URL of the agent API
            user_id: User identifier for the session (each user has their own persona)
        """
        self.api_url = api_url.rstrip('/')
        self.user_id = user_id
        self.session_id = None
        self.message_count = 0
        self.task_queue = TaskQueue()
        self.processing_thread = None
        self.stop_processing = threading.Event()
        self.display_lock = threading.Lock()
        
    def check_health(self) -> bool:
        """Check if the API server is healthy."""
        try:
            response = requests.get(f"{self.api_url}/health", timeout=5)
            if response.status_code == 200:
                data = response.json()
                return data.get("status") == "healthy"
            return False
        except Exception as e:
            print(f"❌ Error connecting to API: {e}")
            return False
    
    def send_message_async(self, message: str) -> str:
        """
        Queue a message to be sent to the agent asynchronously.
        
        Args:
            message: User's message
            
        Returns:
            Task ID for tracking
        """
        # Extract task info from message (simple heuristic)
        task_info = self._analyze_message(message)
        task_id = self.task_queue.add_task(message, task_info)
        
        with self.display_lock:
            print(f"\n✅ Task queued: {task_id}")
            print(f"   Message: {message[:60]}...")
            if task_info["expected_tasks"]:
                print(f"   Expected actions: {', '.join(task_info['expected_tasks'])}")
        
        return task_id
    
    def _analyze_message(self, message: str) -> Dict:
        """Analyze message to predict expected tasks."""
        message_lower = message.lower()
        expected_tasks = []
        
        if any(word in message_lower for word in ["learning objective", "lo ", "los ", "objectives"]):
            expected_tasks.append("generate_lo")
        
        if any(word in message_lower for word in ["module", "lesson", "content", "course"]):
            expected_tasks.append("generate_module")
        
        if any(word in message_lower for word in ["quiz", "test", "questions", "assessment"]):
            expected_tasks.append("generate_quiz")
        
        if any(word in message_lower for word in ["explain", "what is", "how does", "tell me about"]):
            if not expected_tasks:
                expected_tasks.append("answer_question")
        
        return {
            "expected_tasks": expected_tasks,
            "complexity": len(expected_tasks)
        }
    
    def process_task(self, task_id: str):
        """Process a single task by calling the agent API."""
        task = self.task_queue.tasks.get(task_id)
        if not task:
            return
        
        try:
            # Update status
            self.task_queue.update_task(task_id, "processing")
            self.update_task_display()
            
            # Prepare payload
            payload = {
                "message": task["message"],
                "user_id": self.user_id
            }
            
            if self.session_id:
                payload["session_id"] = self.session_id
            
            # Send request
            response = requests.post(
                f"{self.api_url}/agent/chat",
                json=payload,
                timeout=300  # 5 minutes for complex workflows
            )
            
            if response.status_code == 200:
                data = response.json()
                
                # Store session ID for continuity
                if not self.session_id and data.get("session_id"):
                    self.session_id = data["session_id"]
                
                # Update task as completed
                self.task_queue.update_task(task_id, "completed", data)
                
                # Display result
                with self.display_lock:
                    self.display_task_result(task_id, data)
            else:
                self.task_queue.update_task(task_id, "failed", 
                    {"error": f"HTTP {response.status_code}", "details": response.text})
                with self.display_lock:
                    print(f"\n❌ Task {task_id} failed: HTTP {response.status_code}")
        
        except requests.exceptions.Timeout:
            self.task_queue.update_task(task_id, "failed", 
                {"error": "timeout", "details": "Request took too long"})
            with self.display_lock:
                print(f"\n❌ Task {task_id} timed out")
        
        except Exception as e:
            self.task_queue.update_task(task_id, "failed", 
                {"error": str(type(e).__name__), "details": str(e)})
            with self.display_lock:
                print(f"\n❌ Task {task_id} error: {e}")
        
        finally:
            self.update_task_display()
    
    def task_processor_thread(self):
        """Background thread that processes queued tasks."""
        while not self.stop_processing.is_set():
            pending = self.task_queue.get_pending_tasks()
            
            # Process first queued task
            for task in pending:
                if task["status"] == "queued":
                    self.process_task(task["id"])
                    break
            
            # Sleep briefly
            time.sleep(0.5)
    
    def start_task_processor(self):
        """Start the background task processor."""
        if self.processing_thread is None or not self.processing_thread.is_alive():
            self.stop_processing.clear()
            self.processing_thread = threading.Thread(target=self.task_processor_thread, daemon=True)
            self.processing_thread.start()
    
    def stop_task_processor(self):
        """Stop the background task processor."""
        self.stop_processing.set()
        if self.processing_thread:
            self.processing_thread.join(timeout=1.0)
    
    def display_task_result(self, task_id: str, response: dict):
        """Display formatted response for a completed task."""
        print()
        print("=" * 80)
        print(f"📦 TASK COMPLETED: {task_id}")
        print("=" * 80)
        
        # Status
        status = response.get("status", "unknown")
        status_emoji = "✅" if status == "success" else "⚠️"
        print(f"{status_emoji} Status: {status}")
        
        # Intent and confidence
        if "intent" in response:
            intent = response["intent"]
            confidence = response.get("confidence", 0)
            print(f"🎯 Intent: {intent} (confidence: {confidence:.0%})")
        
        # Message
        if "message" in response:
            print(f"\n🤖 Agent:")
            message = response['message']
            # Truncate long messages
            if len(message) > 1500:
                print(f"{message[:1500]}...")
                print(f"   (Full message: {len(message)} characters)")
            else:
                print(f"{message}")
        
        # Tasks executed (for complex workflows)
        if "tasks_executed" in response and response["tasks_executed"] > 0:
            print(f"\n🔧 Tasks Executed: {response['tasks_executed']}")
            
            if "task_results" in response:
                for i, task_result in enumerate(response["task_results"], 1):
                    task_type = task_result.get("task_type", "unknown")
                    status_icon = "✓" if task_result.get("status") == "completed" else "✗"
                    print(f"   {status_icon} {i}. {task_type}")
        
        # Files generated
        if "files_generated" in response and response["files_generated"]:
            print(f"\n📄 Files Generated:")
            for file_path in response["files_generated"]:
                print(f"   • {file_path}")
        
        # Email sent
        if response.get("email_sent"):
            print(f"\n📧 Email sent to: {response.get('email_address', 'recipient')}")
        
        # Session info
        if self.session_id:
            print(f"\n💾 Session: {self.session_id[:8]}...")
        
        # Processing time
        if "processing_time_seconds" in response:
            print(f"⏱️  Time: {response['processing_time_seconds']:.1f}s")
        elif "processing_time_ms" in response:
            print(f"⏱️  Time: {response['processing_time_ms']:.0f}ms")
        
        print("=" * 80)
        print()
    
    def update_task_display(self):
        """Update the task list display."""
        pending = self.task_queue.get_pending_tasks()
        completed = self.task_queue.get_completed_tasks()
        
        if not pending and not completed:
            return
        
        with self.display_lock:
            print("\n" + "─" * 80)
            print("📋 TASK QUEUE STATUS")
            print("─" * 80)
            
            if pending:
                print(f"\n⏳ Pending/Processing ({len(pending)}):")
                for task in pending:
                    status_icon = "🔄" if task["status"] == "processing" else "⏸️"
                    actions = ", ".join(task["info"]["expected_tasks"]) if task["info"]["expected_tasks"] else "unknown"
                    print(f"   {status_icon} {task['id']}: {actions}")
            
            if completed:
                print(f"\n✅ Completed ({len(completed)}):")
                for task in completed[-3:]:  # Show last 3
                    actions = ", ".join(task["info"]["expected_tasks"]) if task["info"]["expected_tasks"] else "unknown"
                    print(f"   ✓ {task['id']}: {actions}")
                if len(completed) > 3:
                    print(f"   ... and {len(completed) - 3} more")
            
            print("─" * 80)
            print()
    
    def run(self):
        """Run interactive chat loop with async task management."""
        # Print header
        print()
        print("=" * 80)
        print("🤖 AGENT CHAT DEMO - Async Task Queue Mode")
        print("=" * 80)
        print()
        print(f"API URL: {self.api_url}")
        print(f"User ID: {self.user_id}")
        print(f"👤 Persona: Unique per user (your preferences are saved)")
        print()
        
        # Check API health
        print("Checking API health...")
        if not self.check_health():
            print("❌ API server is not available!")
            print(f"   Make sure the server is running at {self.api_url}")
            print("   Start it with: ./start_agent.sh")
            return
        
        print("✅ API server is healthy!")
        print()
        
        # Start background task processor
        self.start_task_processor()
        print("🔄 Task processor started")
        print()
        
        print("─" * 80)
        print("Commands:")
        print("  • Type your message to queue a task")
        print("  • 'status' or 's' - Show task queue status")
        print("  • 'clear' - Clear completed tasks and start new session")
        print("  • 'help' - Show example messages")
        print("  • 'quit', 'exit', or 'q' - Exit (processes pending tasks first)")
        print("─" * 80)
        print()
        print("💡 Tip: Each user has their own persona! The agent learns your preferences.")
        print("   Try different user IDs with: python chat_demo.py --user alice")
        print()
        
        # Main chat loop
        try:
            while True:
                try:
                    # Get user input
                    prompt = f"[{self.message_count}] You: "
                    user_input = input(prompt).strip()
                    
                    # Handle special commands
                    if not user_input:
                        continue
                    
                    if user_input.lower() in ['quit', 'exit', 'q']:
                        # Wait for pending tasks
                        pending = self.task_queue.get_pending_tasks()
                        if pending:
                            print(f"\n⏳ Waiting for {len(pending)} pending tasks to complete...")
                            while self.task_queue.get_pending_tasks():
                                time.sleep(1)
                        print("\n👋 Goodbye!")
                        break
                    
                    if user_input.lower() == 'clear':
                        self.task_queue.clear()
                        self.session_id = None
                        self.message_count = 0
                        print("\n🔄 Cleared tasks and started new session\n")
                        continue
                    
                    if user_input.lower() in ['status', 's']:
                        self.update_task_display()
                        continue
                    
                    if user_input.lower() == 'help':
                        self.show_help()
                        continue
                    
                    # Queue message as task
                    self.message_count += 1
                    self.send_message_async(user_input)
                
                except KeyboardInterrupt:
                    print("\n\n⚠️  Interrupted! Pending tasks will be cancelled.")
                    print("👋 Goodbye!")
                    break
                except EOFError:
                    print("\n\n👋 Goodbye!")
                    break
                except Exception as e:
                    print(f"\n❌ Error: {e}\n")
        
        finally:
            # Cleanup
            print("\n� Stopping task processor...")
            self.stop_task_processor()
            
            # Show final status
            all_tasks = self.task_queue.get_all_tasks()
            if all_tasks:
                completed = len([t for t in all_tasks if t["status"] == "completed"])
                failed = len([t for t in all_tasks if t["status"] == "failed"])
                print(f"\n📊 Final Stats: {completed} completed, {failed} failed, {len(all_tasks)} total")
    
    def show_help(self):
        """Show example messages."""
        print()
        print("=" * 80)
        print("📚 EXAMPLE MESSAGES")
        print("=" * 80)
        print()
        print("💬 Simple Questions (fast, immediate):")
        print("  • What is machine learning?")
        print("  • Explain neural networks")
        print("  • How does backpropagation work?")
        print()
        print("🎯 Generate Learning Objectives (~10-15s):")
        print("  • Create learning objectives for Python programming")
        print("  • Generate LOs for deep learning")
        print()
        print("📚 Generate Module (~30-60s):")
        print("  • Create a module on convolutional neural networks")
        print("  • Generate content about data structures")
        print()
        print("❓ Generate Quiz (~20-30s):")
        print("  • Create a quiz on machine learning basics")
        print("  • Generate test questions about algorithms")
        print()
        print("🔥 Complex Workflows (60-120s, multiple tasks):")
        print("  • Create a complete course on RNNs with objectives, module, and quiz")
        print("  • Build a learning package for Python with all materials")
        print("  • I want to learn about transformers and quiz me on it")
        print()
        print("📧 With Email:")
        print("  • Create a module on Python and email to student@example.com")
        print()
        print("💡 Persona & Context:")
        print("  • Each user_id has their own persona (learning preferences)")
        print("  • The agent remembers your conversation within a session")
        print("  • Try: 'What is RNN?' then 'Quiz me on the same'")
        print()
        print("⚡ Task Queue Benefits:")
        print("  • Queue multiple requests without waiting")
        print("  • See real-time status of all tasks")
        print("  • Results displayed as they complete")
        print()
        print("=" * 80)
        print()


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Interactive chat demo for Agent API with async task queue",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Features:
  • Async task queue - Queue multiple requests without waiting
  • Real-time task status - See what's queued, processing, and completed
  • Per-user personas - Each user_id has their own learning preferences
  • Conversation context - Agent remembers within session
  • Task outputs displayed as ready

Examples:
  python chat_demo.py
  python chat_demo.py --url http://localhost:8001
  python chat_demo.py --user alice    # Alice gets her own persona
  python chat_demo.py --user bob      # Bob gets a different persona

Persona Info:
  Each user_id maintains separate:
  • Learning preferences and style
  • Knowledge level assessments
  • Conversation history
  • Personalized responses
  
  Try different users to see how the agent adapts!
        """
    )
    
    parser.add_argument(
        '--url',
        type=str,
        default='http://localhost:8001',
        help='API base URL (default: http://localhost:8001)'
    )
    
    parser.add_argument(
        '--user',
        type=str,
        default='demo_user',
        help='User ID - each user has their own persona (default: demo_user)'
    )
    
    args = parser.parse_args()
    
    # Create and run chat demo
    print()
    print("╔" + "═" * 78 + "╗")
    print("║" + " " * 20 + "AGENT CHAT DEMO - ASYNC MODE" + " " * 30 + "║")
    print("╚" + "═" * 78 + "╝")
    
    demo = ChatDemo(api_url=args.url, user_id=args.user)
    demo.run()


if __name__ == "__main__":
    main()
