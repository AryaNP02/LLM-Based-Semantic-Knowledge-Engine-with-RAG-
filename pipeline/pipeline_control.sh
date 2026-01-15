#!/bin/bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIPELINE_SCRIPT="${PROJECT_DIR}/run_pipeline.sh"

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

show_help() {
    echo -e "${BLUE}Pipeline Control - Quick Commands${NC}"
    echo ""
    echo "Usage: ./pipeline_control.sh [command]"
    echo ""
    echo "Commands:"
    echo "  start         Start the full pipeline (crawler + monitoring)"
    echo "  start-fast    Start with faster check interval (2 min, 5 entries)"
    echo "  start-test    Start in test mode (1 min check, 2 entries)"
    echo "  once          Process existing content once and exit"
    echo "  stop          Stop the crawler daemon"
    echo "  status        Show pipeline status"
    echo "  logs          Show recent pipeline logs"
    echo "  clean         Clean up PID files and stop all"
    echo ""
    echo "Examples:"
    echo "  ./pipeline_control.sh start         # Standard mode"
    echo "  ./pipeline_control.sh start-fast    # Faster processing"
    echo "  ./pipeline_control.sh once          # One-time processing"
    echo "  ./pipeline_control.sh stop          # Stop crawler"
    exit 0
}

case "$1" in
    start)
        echo -e "${GREEN}Starting pipeline in standard mode...${NC}"
        echo "  - Crawler interval: 60 minutes"
        echo "  - Check interval: 5 minutes"
        echo "  - Min entries: 10"
        echo ""
        "${PIPELINE_SCRIPT}" \
            --min-entries 10 \
            --check-interval 5 \
            --crawler-interval 60 \
            --total-words 1000 \
            --batch-size 1000
        ;;
    
    start-fast)
        echo -e "${GREEN}Starting pipeline in fast mode...${NC}"
        echo "  - Crawler interval: 30 minutes"
        echo "  - Check interval: 2 minutes"
        echo "  - Min entries: 5"
        echo ""
        "${PIPELINE_SCRIPT}" \
            --min-entries 5 \
            --check-interval 2 \
            --crawler-interval 30 \
            --total-words 800 \
            --batch-size 500
        ;;
    
    start-test)
        echo -e "${YELLOW}Starting pipeline in TEST mode...${NC}"
        echo "  - Crawler interval: 2 minutes (FAST - for testing only)"
        echo "  - Check interval: 1 minute"
        echo "  - Min entries: 2"
        echo ""
        "${PIPELINE_SCRIPT}" \
            --min-entries 2 \
            --check-interval 1 \
            --crawler-interval 0 \
            --total-words 500 \
            --batch-size 100
        ;;
    
    once)
        echo -e "${BLUE}Processing existing content once...${NC}"
        "${PIPELINE_SCRIPT}" --once --no-crawler
        ;;
    
    stop)
        echo -e "${YELLOW}Stopping crawler...${NC}"
        "${PIPELINE_SCRIPT}" --stop-crawler
        ;;
    
    status)
        echo -e "${BLUE}Checking pipeline status...${NC}"
        echo ""
        
        # Check crawler
        if [ -f "${PROJECT_DIR}/.crawler_daemon.pid" ]; then
            pid=$(cat "${PROJECT_DIR}/.crawler_daemon.pid")
            if ps -p "$pid" > /dev/null 2>&1; then
                echo -e "${GREEN}✓ Crawler: RUNNING${NC} (PID: $pid)"
            else
                echo -e "${RED}✗ Crawler: STOPPED${NC} (stale PID file)"
            fi
        else
            echo -e "${YELLOW}○ Crawler: NOT STARTED${NC}"
        fi
        
        # Check unprocessed entries
        if [ -d "${PROJECT_DIR}/data/ai_news" ]; then
            count=$(find "${PROJECT_DIR}/data/ai_news" -maxdepth 1 -name "final_output_*.txt" -type f 2>/dev/null | wc -l)
            echo -e "${BLUE}ℹ Unprocessed entries:${NC} $count"
        fi
        
        # Check vector stores
        if [ -d "${PROJECT_DIR}/data/vector_stores/primary_vs" ]; then
            echo -e "${GREEN}✓ Vector stores: EXISTS${NC}"
        else
            echo -e "${YELLOW}○ Vector stores: NOT CREATED${NC}"
        fi
        
        echo ""
        echo "Recent logs (last 10 lines):"
        echo "---"
        tail -n 10 "${PROJECT_DIR}/data/logs/pipeline.log" 2>/dev/null || echo "No logs yet"
        ;;
    
    logs)
        echo -e "${BLUE}Recent pipeline logs (last 30 lines):${NC}"
        echo "========================================"
        tail -n 30 "${PROJECT_DIR}/data/logs/pipeline.log" 2>/dev/null || echo "No logs yet"
        echo ""
        echo "For full logs, see:"
        echo "  Pipeline: data/logs/pipeline.log"
        echo "  Crawler:  data/logs/crawler.log"
        echo "  Processing: data/logs/processing.log"
        echo "  Indexing: data/logs/indexing.log"
        ;;
    
    clean)
        echo -e "${YELLOW}Cleaning up pipeline...${NC}"
        "${PIPELINE_SCRIPT}" --stop-crawler
        rm -f "${PROJECT_DIR}/.crawler_daemon.pid"
        rm -f "${PROJECT_DIR}/.pipeline_monitor.pid"
        echo -e "${GREEN}✓ Cleanup complete${NC}"
        ;;
    
    help|--help|-h|"")
        show_help
        ;;
    
    *)
        echo -e "${RED}Unknown command: $1${NC}"
        echo ""
        show_help
        ;;
esac
