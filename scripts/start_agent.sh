#!/bin/bash

# Start Agent Script - Launch both API servers with logging
# This script starts the LMA API server and the Agent API server

set -e  # Exit on error

# Get script directory (repository root)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Create logs directory
LOGS_DIR="$SCRIPT_DIR/logs"
mkdir -p "$LOGS_DIR"

# Log files
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
LMA_LOG="$LOGS_DIR/lma_server_${TIMESTAMP}.log"
AGENT_LOG="$LOGS_DIR/agent_server_${TIMESTAMP}.log"
COMBINED_LOG="$LOGS_DIR/combined_${TIMESTAMP}.log"

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Starting LMA Agent System${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${BLUE}Log files:${NC}"
echo -e "  LMA Server:    $LMA_LOG"
echo -e "  Agent Server:  $AGENT_LOG"
echo -e "  Combined:      $COMBINED_LOG"
echo ""

# Function to cleanup on exit
cleanup() {
    echo ""
    echo -e "${YELLOW}Shutting down servers...${NC}"
    
    # Kill process groups
    if [ ! -z "$LMA_PID" ]; then
        kill -TERM -$LMA_PID 2>/dev/null || true
    fi
    if [ ! -z "$AGENT_PID" ]; then
        kill -TERM -$AGENT_PID 2>/dev/null || true
    fi
    
    # Wait a bit
    sleep 2
    
    # Force kill if still running
    if [ ! -z "$LMA_PID" ]; then
        kill -9 -$LMA_PID 2>/dev/null || true
    fi
    if [ ! -z "$AGENT_PID" ]; then
        kill -9 -$AGENT_PID 2>/dev/null || true
    fi
    
    echo -e "${GREEN}Servers stopped${NC}"
    exit 0
}

# Trap SIGINT and SIGTERM
trap cleanup SIGINT SIGTERM

# Start LMA API Server (in api-server directory)
echo -e "${BLUE}Starting LMA API Server (port 8000)...${NC}"
cd "$SCRIPT_DIR/api-server"
python server.py > "$LMA_LOG" 2>&1 &
LMA_PID=$!
echo "  PID: $LMA_PID"

# Wait a bit for server to start
sleep 3

# Check if LMA server is running
if ! kill -0 $LMA_PID 2>/dev/null; then
    echo -e "${YELLOW}Error: LMA server failed to start${NC}"
    echo "Check log: $LMA_LOG"
    exit 1
fi

# Start Agent API Server (in sme/agent directory)
echo -e "${BLUE}Starting Agent API Server (port 8001)...${NC}"
cd "$SCRIPT_DIR/sme/agent"
python api.py > "$AGENT_LOG" 2>&1 &
AGENT_PID=$!
echo "  PID: $AGENT_PID"

# Wait a bit for server to start
sleep 3

# Check if Agent server is running
if ! kill -0 $AGENT_PID 2>/dev/null; then
    echo -e "${YELLOW}Error: Agent server failed to start${NC}"
    echo "Check log: $AGENT_LOG"
    cleanup
    exit 1
fi

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}✅ Both servers are running!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${BLUE}LMA API Server:${NC}     http://localhost:8000 (PID: $LMA_PID)"
echo -e "${BLUE}Agent API Server:${NC}   http://localhost:8001 (PID: $AGENT_PID)"
echo ""
echo -e "${YELLOW}Press Ctrl+C to stop all servers${NC}"
echo ""

# Tail combined logs (interleaved from both servers)
(tail -f "$LMA_LOG" | sed "s/^/[LMA] /" & tail -f "$AGENT_LOG" | sed "s/^/[AGENT] /") > "$COMBINED_LOG" &
TAIL_PID=$!

# Wait for user interrupt
wait
