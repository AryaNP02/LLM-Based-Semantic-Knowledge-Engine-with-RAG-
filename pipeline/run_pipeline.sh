#!/bin/bash




################################################################################
# This script manages the complete pipeline:
# 1. Runs the AI news crawler in background (daemon mode)
# 2. Monitors for accumulated content (default: 10 entries)
# 3. Processes documents and creates chunks
# 4. Incrementally adds chunks to existing vector stores
# 5. Repeats the monitoring cycle
#
# Usage:
#   ./run_pipeline.sh [options]
#
# Options:
#   --min-entries N       Minimum entries before processing (default: 10)
#   --check-interval N    Minutes between content checks (default: 5)
#   --crawler-interval N  Minutes between crawler runs (default: 60)
#   --total-words N       Total words per crawler run (default: 1000)
#   --batch-size N        Batch size for indexing (default: 1000)
#   --stop-crawler        Stop the crawler daemon if running
#   --no-crawler          Don't start crawler (process existing content only)
#   --once                Run processing once and exit (no monitoring loop)
#   --help                Show this help message
################################################################################

set -e  # Exit on error

# Default configuration
MIN_ENTRIES=10
CHECK_INTERVAL=5  # minutes
CRAWLER_INTERVAL=1  # minutes (change to 60 for production, 1 for rapid testing)
TOTAL_WORDS=1000
BATCH_SIZE=1000
STOP_CRAWLER=false
NO_CRAWLER=false
RUN_ONCE=false

# Directories
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${PROJECT_DIR}/data"
AI_NEWS_DIR="${DATA_DIR}/ai_news"
PROCESSED_DIR="${DATA_DIR}/processed"
VECTOR_STORES_DIR="${DATA_DIR}/vector_stores"
LOGS_DIR="${DATA_DIR}/logs"

# PID files
CRAWLER_PID_FILE="${PROJECT_DIR}/.crawler_daemon.pid"
PIPELINE_PID_FILE="${PROJECT_DIR}/.pipeline_monitor.pid"

# Log files
CRAWLER_LOG="${LOGS_DIR}/crawler.log"
PROCESSING_LOG="${LOGS_DIR}/processing.log"
INDEXING_LOG="${LOGS_DIR}/indexing.log"
PIPELINE_LOG="${LOGS_DIR}/pipeline.log"

# Virtual environment (check parent directory first)
if [ -d "${PROJECT_DIR}/.venv" ]; then
    VENV_DIR="${PROJECT_DIR}/.venv"
elif [ -d "${PROJECT_DIR}/../.venv" ]; then
    VENV_DIR="${PROJECT_DIR}/../.venv"
else
    VENV_DIR="${PROJECT_DIR}/.venv"  # fallback
fi

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

################################################################################
# Helper Functions
################################################################################

log() {
    echo -e "${BLUE}[$(date +'%Y-%m-%d %H:%M:%S')]${NC} $*" | tee -a "${PIPELINE_LOG}"
}

log_success() {
    echo -e "${GREEN}[$(date +'%Y-%m-%d %H:%M:%S')] ✓${NC} $*" | tee -a "${PIPELINE_LOG}"
}

log_warning() {
    echo -e "${YELLOW}[$(date +'%Y-%m-%d %H:%M:%S')] ⚠${NC} $*" | tee -a "${PIPELINE_LOG}"
}

log_error() {
    echo -e "${RED}[$(date +'%Y-%m-%d %H:%M:%S')] ✗${NC} $*" | tee -a "${PIPELINE_LOG}"
}

show_help() {
    grep '^#' "$0" | grep -v '#!/bin/bash' | sed 's/^# //' | sed 's/^#//'
    exit 0
}

check_dependencies() {
    log "Checking dependencies..."
    
    if [ ! -d "${VENV_DIR}" ]; then
        log_error "Virtual environment not found at ${VENV_DIR}"
        log_error "Please create it first: python -m venv .venv"
        exit 1
    fi
    
    if [ ! -f "${PROJECT_DIR}/ai_news_crawler.py" ]; then
        log_error "Crawler script not found: ai_news_crawler.py"
        exit 1
    fi
    
    if [ ! -f "${PROJECT_DIR}/process_documents_enhanced.py" ]; then
        log_error "Processing script not found: process_documents_enhanced.py"
        exit 1
    fi
    
    if [ ! -f "${PROJECT_DIR}/embedding.py" ]; then
        log_error "Indexing script not found: embedding.py"
        exit 1
    fi
    
    log_success "All dependencies found"
}

setup_directories() {
    log "Setting up directories..."
    mkdir -p "${DATA_DIR}"
    mkdir -p "${AI_NEWS_DIR}/text"
    mkdir -p "${AI_NEWS_DIR}/metadata"
    mkdir -p "${PROCESSED_DIR}"
    mkdir -p "${VECTOR_STORES_DIR}"
    mkdir -p "${LOGS_DIR}"
    log_success "Directories ready"
}

activate_venv() {
    # shellcheck source=/dev/null
    source "${VENV_DIR}/bin/activate"
}

count_unprocessed_files() {
    # Count final_output_*.txt files in ai_news directory (these are ready to process)
    if [ -d "${AI_NEWS_DIR}" ]; then
        find "${AI_NEWS_DIR}" -maxdepth 1 -name "final_output_*.txt" -type f | wc -l
    else
        echo 0
    fi
}

count_processed_entries() {
    # Count success log entries to track what's been processed
    if [ -f "${PIPELINE_LOG}" ]; then
        grep -c "Successfully processed entry" "${PIPELINE_LOG}" 2>/dev/null || echo 0
    else
        echo 0
    fi
}

is_crawler_running() {
    if [ -f "${CRAWLER_PID_FILE}" ]; then
        pid=$(cat "${CRAWLER_PID_FILE}")
        if ps -p "$pid" > /dev/null 2>&1; then
            return 0  # Running
        else
            rm -f "${CRAWLER_PID_FILE}"
            return 1  # Not running
        fi
    fi
    return 1  # Not running
}

start_crawler() {
    if is_crawler_running; then
        log_warning "Crawler is already running (PID: $(cat "${CRAWLER_PID_FILE}"))"
        return 0
    fi
    
    log "Starting crawler daemon (interval: ${CRAWLER_INTERVAL}m, words: ${TOTAL_WORDS})..."
    
    activate_venv
    
    nohup python "${PROJECT_DIR}/ai_news_crawler.py" \
        --daemon \
        --interval "${CRAWLER_INTERVAL}" \
        --total-words "${TOTAL_WORDS}" \
        > "${CRAWLER_LOG}" 2>&1 &
    
    echo $! > "${CRAWLER_PID_FILE}"
    
    sleep 2
    
    if is_crawler_running; then
        log_success "Crawler started successfully (PID: $(cat "${CRAWLER_PID_FILE}"))"
        log "Crawler logs: ${CRAWLER_LOG}"
        return 0
    else
        log_error "Failed to start crawler"
        rm -f "${CRAWLER_PID_FILE}"
        return 1
    fi
}

stop_crawler() {
    if is_crawler_running; then
        pid=$(cat "${CRAWLER_PID_FILE}")
        log "Stopping crawler (PID: ${pid})..."
        kill "$pid" 2>/dev/null || true
        sleep 2
        
        if ps -p "$pid" > /dev/null 2>&1; then
            log_warning "Crawler didn't stop gracefully, forcing..."
            kill -9 "$pid" 2>/dev/null || true
        fi
        
        rm -f "${CRAWLER_PID_FILE}"
        log_success "Crawler stopped"
    else
        log_warning "Crawler is not running"
    fi
}

process_and_index() {
    local entry_count=$1
    
    log "=========================================="
    log "Processing ${entry_count} accumulated entries"
    log "=========================================="
    
    activate_venv
    
    # Step 0: Move final_output files to text directory for processing
    log "Step 0: Preparing files for processing..."
    
    moved_count=0
    for file in "${AI_NEWS_DIR}"/final_output_*.txt; do
        if [ -f "$file" ]; then
            mv "$file" "${AI_NEWS_DIR}/text/"
            ((moved_count++))
        fi
    done
    
    log_success "Moved ${moved_count} final_output files to text directory"
    
    # Step 1: Process documents and create chunks
    log "Step 1: Processing documents and creating chunks..."
    
    # Create a temporary directory for new chunks only
    NEW_CHUNKS_DIR="${PROCESSED_DIR}/new_chunks_$(date +'%Y%m%d_%H%M%S')"
    mkdir -p "${NEW_CHUNKS_DIR}"
    
    if ! python "${PROJECT_DIR}/process_documents_enhanced.py" \
        --input_dir "${AI_NEWS_DIR}/text" \
        --output_dir "${NEW_CHUNKS_DIR}" \
        --continue \
        --hierarchical \
        >> "${PROCESSING_LOG}" 2>&1; then
        log_error "Document processing failed. Check ${PROCESSING_LOG}"
        return 1
    fi
    
    log_success "Document processing completed"
    
    # Count new chunks created
    NEW_CHUNK_COUNT=$(find "${NEW_CHUNKS_DIR}/chunks" -name "*.json" -type f 2>/dev/null | wc -l)
    log "Created ${NEW_CHUNK_COUNT} new chunks"
    
    if [ "$NEW_CHUNK_COUNT" -eq 0 ]; then
        log_warning "No new chunks created. Skipping indexing."
        return 0
    fi
    
    # Step 2: Add chunks to vector stores incrementally
    log "Step 2: Adding NEW chunks to vector stores (incremental mode)..."
    
    if [ -d "${VECTOR_STORES_DIR}/primary_vs" ] || [ -d "${VECTOR_STORES_DIR}/domain_vs" ]; then
        log "Existing vector stores found - adding ONLY new chunks incrementally"
        INDEX_MODE="--incremental"
    else
        log "No existing vector stores - creating new ones"
        INDEX_MODE=""
    fi
    
    # Use the NEW chunks directory, not the main one!
    if ! python "${PROJECT_DIR}/embedding.py" \
        --chunks_dir "${NEW_CHUNKS_DIR}/chunks" \
        --output_dir "${VECTOR_STORES_DIR}" \
        --batch-size "${BATCH_SIZE}" \
        --checkpoint-interval 10 \
        --device cuda \
        --hierarchical \
        ${INDEX_MODE} \
        >> "${INDEXING_LOG}" 2>&1; then
        log_error "Indexing failed. Check ${INDEXING_LOG}"
        return 1
    fi
    
    log_success "Indexing completed"
    
    # Move new chunks to main chunks directory after successful indexing
    log "Merging new chunks into main chunks directory..."
    if [ -d "${NEW_CHUNKS_DIR}/chunks" ]; then
        mv "${NEW_CHUNKS_DIR}/chunks"/*.json "${PROCESSED_DIR}/chunks/" 2>/dev/null || true
        mv "${NEW_CHUNKS_DIR}/chunks"/*.txt "${PROCESSED_DIR}/chunks/" 2>/dev/null || true
    fi
    
    # Clean up temporary directory
    rm -rf "${NEW_CHUNKS_DIR}"
    log_success "New chunks merged successfully"
    
    # Step 3: Clean up processed files
    log "Step 3: Cleaning up processed text files..."
    
    processed_count=0
    if [ -d "${AI_NEWS_DIR}/text" ]; then
        # Move processed files to archive
        archive_dir="${AI_NEWS_DIR}/text_archive/$(date +'%Y%m%d_%H%M%S')"
        mkdir -p "${archive_dir}"
        
        for file in "${AI_NEWS_DIR}/text"/*.txt; do
            if [ -f "$file" ]; then
                mv "$file" "${archive_dir}/"
                ((processed_count++))
            fi
        done
    fi
    
    log_success "Moved ${processed_count} files to archive"
    log "Successfully processed entry (total processed files: ${processed_count})" >> "${PIPELINE_LOG}"
    
    log "=========================================="
    log_success "Pipeline cycle completed successfully"
    log "=========================================="
    
    return 0
}

monitor_and_process() {
    log "Starting pipeline monitoring (checking every ${CHECK_INTERVAL}m for ${MIN_ENTRIES}+ entries)..."
    
    while true; do
        unprocessed=$(count_unprocessed_files)
        
        if [ "$unprocessed" -ge "$MIN_ENTRIES" ]; then
            log_success "Found ${unprocessed} unprocessed entries (threshold: ${MIN_ENTRIES})"
            
            if process_and_index "$unprocessed"; then
                log_success "Processing cycle completed successfully"
            else
                log_error "Processing cycle failed"
            fi
        else
            log "Current unprocessed entries: ${unprocessed}/${MIN_ENTRIES} (waiting...)"
        fi
        
        if [ "$RUN_ONCE" = true ]; then
            log "Single run mode - exiting"
            break
        fi
        
        # Wait before next check
        log "Next check in ${CHECK_INTERVAL} minutes"
        sleep $((CHECK_INTERVAL * 60))
    done
}

show_status() {
    log "=========================================="
    log "Pipeline Status"
    log "=========================================="
    
    if is_crawler_running; then
        log_success "Crawler: RUNNING (PID: $(cat "${CRAWLER_PID_FILE}"))"
    else
        log_warning "Crawler: NOT RUNNING"
    fi
    
    local unprocessed=$(count_unprocessed_files)
    log "Unprocessed entries: ${unprocessed}"
    
    if [ -d "${VECTOR_STORES_DIR}/primary_vs" ]; then
        log_success "Vector stores: EXISTS"
    else
        log_warning "Vector stores: NOT CREATED YET"
    fi
    
    log "=========================================="
    log "Logs:"
    log "  Pipeline: ${PIPELINE_LOG}"
    log "  Crawler:  ${CRAWLER_LOG}"
    log "  Processing: ${PROCESSING_LOG}"
    log "  Indexing: ${INDEXING_LOG}"
    log "=========================================="
}

cleanup_on_exit() {
    log "Received interrupt signal - cleaning up..."
    
    if [ "$NO_CRAWLER" = false ]; then
        stop_crawler
    fi
    
    rm -f "${PIPELINE_PID_FILE}"
    log "Cleanup completed"
    exit 0
}

################################################################################
# Main Script
################################################################################

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --min-entries)
            MIN_ENTRIES="$2"
            shift 2
            ;;
        --check-interval)
            CHECK_INTERVAL="$2"
            shift 2
            ;;
        --crawler-interval)
            CRAWLER_INTERVAL="$2"
            shift 2
            ;;
        --total-words)
            TOTAL_WORDS="$2"
            shift 2
            ;;
        --batch-size)
            BATCH_SIZE="$2"
            shift 2
            ;;
        --stop-crawler)
            STOP_CRAWLER=true
            shift
            ;;
        --no-crawler)
            NO_CRAWLER=true
            shift
            ;;
        --once)
            RUN_ONCE=true
            shift
            ;;
        --help)
            show_help
            ;;
        *)
            log_error "Unknown option: $1"
            show_help
            ;;
    esac
done

# Handle special commands
if [ "$STOP_CRAWLER" = true ]; then
    stop_crawler
    exit 0
fi

# Setup signal handlers
trap cleanup_on_exit INT TERM

# Main execution
log "=========================================="
log "AI News Processing Pipeline"
log "=========================================="
log "Configuration:"
log "  Min entries for processing: ${MIN_ENTRIES}"
log "  Check interval: ${CHECK_INTERVAL} minutes"
log "  Crawler interval: ${CRAWLER_INTERVAL} minutes"
log "  Words per crawler run: ${TOTAL_WORDS}"
log "  Indexing batch size: ${BATCH_SIZE}"
log "  Run mode: $([ "$RUN_ONCE" = true ] && echo "ONCE" || echo "CONTINUOUS")"
log "=========================================="

# Check dependencies and setup
check_dependencies
setup_directories

# Start crawler if needed
if [ "$NO_CRAWLER" = false ]; then
    start_crawler || {
        log_error "Failed to start crawler - aborting"
        exit 1
    }
else
    log_warning "Crawler disabled (--no-crawler flag)"
fi

# Save pipeline PID
echo $$ > "${PIPELINE_PID_FILE}"

# Show initial status
show_status

# Start monitoring and processing loop
log ""
monitor_and_process

# Cleanup (only reached in RUN_ONCE mode)
if [ "$NO_CRAWLER" = false ]; then
    stop_crawler
fi

rm -f "${PIPELINE_PID_FILE}"
log_success "Pipeline finished"
