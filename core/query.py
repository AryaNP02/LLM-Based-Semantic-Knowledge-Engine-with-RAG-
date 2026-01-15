import argparse
from embedding import DocumentEmbedder
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings

def load_vector_stores(vs_dir: str, device: str = None):
    """Load existing vector stores"""
    primary_vs = FAISS.load_local(
        f"{vs_dir}/primary_vs",
        HuggingFaceEmbeddings(
            model_name="all-mpnet-base-v2",
            model_kwargs={"device": device}
        ),
        allow_dangerous_deserialization=True  # Add flag for trusted local files
    )
    
    domain_vs = FAISS.load_local(
        f"{vs_dir}/domain_vs",
        HuggingFaceEmbeddings(
            model_name="allenai/scibert_scivocab_uncased",
            model_kwargs={"device": device}
        ),
        allow_dangerous_deserialization=True  # Add flag for trusted local files
    )
    
    return primary_vs, domain_vs

def main():
    parser = argparse.ArgumentParser(description="Query existing vector stores")
    parser.add_argument(
        '--vs_dir',
        type=str,
        default='data/vector_stores',
        help='Directory containing vector stores'
    )
    parser.add_argument(
        '--query',
        type=str,
        required=True,
        help='Search query'
    )
    parser.add_argument(
        '--k',
        type=int,
        default=5,
        help='Number of results to return'
    )
    parser.add_argument(
        '--device',
        type=str,
        choices=['cuda', 'cpu'],
        default=None,
        help='Device to use for embeddings'
    )
    
    args = parser.parse_args()
    
    # Initialize embedder
    embedder = DocumentEmbedder(device=args.device)
    
    # Load existing vector stores
    embedder.primary_vs, embedder.domain_vs = load_vector_stores(args.vs_dir, args.device)
    
    # Perform search with IMPROVED settings
    results = embedder.hybrid_search(
        query=args.query,
        k=args.k,
        rerank=True,
        rerank_weight=0.98,  # High weight on semantic reranking (98% semantic!)
        use_query_expansion=True  # Enable query expansion with synonyms
    )
    
    # Display results
    print("\nSearch Results:")
    print("="*80)
    for idx, result in enumerate(results, 1):
        print(f"\n{idx}. Final Score: {result.get('final_score', result['score']):.4f}")
        if 'boost_factor' in result:
            print(f"   Boost Factor: {result['boost_factor']:.2f}x")
        if 'rerank_score' in result:
            print(f"   Rerank Score: {result['rerank_score']:.4f}")
            print(f"   Base Score: {result['score']:.4f}")
        if 'query_variant' in result:
            print(f"   Matched Query: '{result['query_variant']}'")
        
        # New metadata
        metadata = result['metadata']
        print(f"   Granularity: {metadata.get('granularity', 'unknown')}")
        if 'section_type' in metadata:
            print(f"   Section Type: {metadata['section_type']}")
        if 'content_depth' in metadata:
            print(f"   Content Depth: {metadata['content_depth']:.1f}/10")
        if 'explains_topic' in metadata:
            explains = "✓ Explains" if metadata['explains_topic'] else "✗ Just mentions"
            print(f"   {explains}")
        if 'topic_in_heading' in metadata:
            heading = "✓ In heading" if metadata['topic_in_heading'] else "✗ Not in heading"
            print(f"   {heading}")
        if 'is_dedicated_section' in metadata:
            dedicated = "✓ Dedicated section" if metadata['is_dedicated_section'] else "✗ Passing mention"
            print(f"   {dedicated}")
        if 'doc_position' in metadata:
            print(f"   Document Position: {metadata['doc_position']}")
        
        print(f"   Source: {metadata.get('filename', 'Unknown')}")
        print(f"   Page: {metadata.get('page', 'N/A')}")
        print(f"\n   Content Preview:")
        print(f"   {result['content']}...")
        print("-"*80)

if __name__ == "__main__":
    main()