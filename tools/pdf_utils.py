"""
PDF Conversion Utilities
Converts markdown to PDF using weasyprint
Supports LaTeX math rendering
"""

import os
import tempfile
import re
from typing import Optional
import markdown
from weasyprint import HTML, CSS
from weasyprint.text.fonts import FontConfiguration


def process_latex_math(content: str) -> str:
    """
    Convert LaTeX math expressions to HTML for PDF rendering.
    Handles both inline ($...$) and display ($$...$$) math.
    Also handles common LaTeX commands for better readability.
    
    Args:
        content: Markdown content with LaTeX math
        
    Returns:
        Content with LaTeX converted to styled HTML
    """
    
    def format_latex(latex: str) -> str:
        """Format LaTeX for better HTML display."""
        # Replace common LaTeX commands with Unicode/HTML equivalents
        replacements = {
            r'\alpha': 'α',
            r'\beta': 'β',
            r'\gamma': 'γ',
            r'\delta': 'δ',
            r'\epsilon': 'ε',
            r'\theta': 'θ',
            r'\lambda': 'λ',
            r'\mu': 'μ',
            r'\sigma': 'σ',
            r'\tau': 'τ',
            r'\phi': 'φ',
            r'\omega': 'ω',
            r'\pi': 'π',
            r'\eta': 'η',
            r'\nabla': '∇',
            r'\partial': '∂',
            r'\infty': '∞',
            r'\sum': '∑',
            r'\prod': '∏',
            r'\int': '∫',
            r'\pm': '±',
            r'\times': '×',
            r'\div': '÷',
            r'\leq': '≤',
            r'\geq': '≥',
            r'\neq': '≠',
            r'\approx': '≈',
            r'\equiv': '≡',
            r'\in': '∈',
            r'\subset': '⊂',
            r'\supset': '⊃',
            r'\cup': '∪',
            r'\cap': '∩',
            r'\rightarrow': '→',
            r'\leftarrow': '←',
            r'\Rightarrow': '⇒',
            r'\Leftarrow': '⇐',
            r'\cdot': '·',
        }
        
        for latex_cmd, unicode_char in replacements.items():
            latex = latex.replace(latex_cmd, unicode_char)
        
        # Handle \frac{a}{b} -> a/b
        latex = re.sub(r'\\frac\{([^}]+)\}\{([^}]+)\}', r'(\1)/(\2)', latex)
        
        # Handle subscripts: x_i -> x_i, x_{ij} -> x_ij
        latex = re.sub(r'([a-zA-Z0-9]|\\[a-zA-Z]+)_\{([^}]+)\}', r'\1<sub>\2</sub>', latex)
        latex = re.sub(r'([a-zA-Z0-9]|\\[a-zA-Z]+)_([a-zA-Z0-9])', r'\1<sub>\2</sub>', latex)
        
        # Handle superscripts: x^2 -> x², x^{ij} -> x^ij
        latex = re.sub(r'([a-zA-Z0-9]|\\[a-zA-Z]+)\^\{([^}]+)\}', r'\1<sup>\2</sup>', latex)
        latex = re.sub(r'([a-zA-Z0-9]|\\[a-zA-Z]+)\^([a-zA-Z0-9])', r'\1<sup>\2</sup>', latex)
        
        # Handle \text{...}
        latex = re.sub(r'\\text\{([^}]+)\}', r'\1', latex)
        
        # Handle \mathbf{...}
        latex = re.sub(r'\\mathbf\{([^}]+)\}', r'<strong>\1</strong>', latex)
        
        # Handle \sqrt{...}
        latex = re.sub(r'\\sqrt\{([^}]+)\}', r'√(\1)', latex)
        
        # Handle \left and \right delimiters
        latex = latex.replace(r'\left(', '(').replace(r'\right)', ')')
        latex = latex.replace(r'\left[', '[').replace(r'\right]', ']')
        latex = latex.replace(r'\left\{', '{').replace(r'\right\}', '}')
        
        return latex
    
    # Handle display math ($$...$$) first - must be done before inline math
    def replace_display_math(match):
        latex = match.group(1).strip()
        formatted = format_latex(latex)
        # Convert to styled HTML (italicized, centered, monospace for formulas)
        return f'<div style="text-align: center; font-family: \'Cambria Math\', \'Times New Roman\', serif; margin: 15px 0; font-size: 11pt; line-height: 1.8;">{formatted}</div>'
    
    content = re.sub(r'\$\$(.*?)\$\$', replace_display_math, content, flags=re.DOTALL)
    
    # Handle inline math ($...$) - avoid matching escaped \$ or already processed $$
    def replace_inline_math(match):
        latex = match.group(1).strip()
        formatted = format_latex(latex)
        # Convert to styled HTML (italicized, math font)
        return f'<span style="font-family: \'Cambria Math\', \'Times New Roman\', serif; font-style: italic; color: #2c3e50;">{formatted}</span>'
    
    content = re.sub(r'(?<!\$)\$(?!\$)([^\$\n]+?)\$(?!\$)', replace_inline_math, content)
    
    return content


def convert_md_to_pdf(
    markdown_path: str,
    pdf_path: str,
    css: Optional[str] = None
) -> bool:
    """
    Convert markdown file to PDF.
    
    Args:
        markdown_path: Path to markdown file
        pdf_path: Path to output PDF file
        css: Optional CSS string for styling
        
    Returns:
        True if successful, False otherwise
    """
    try:
        # Read markdown content
        with open(markdown_path, 'r', encoding='utf-8') as f:
            md_content = f.read()
        
        # Process LaTeX math expressions before markdown conversion
        md_content = process_latex_math(md_content)
        
        # Convert markdown to HTML
        html_content = markdown.markdown(
            md_content,
            extensions=[
                'markdown.extensions.extra',
                'markdown.extensions.codehilite',
                'markdown.extensions.tables',
                'markdown.extensions.toc',
                'markdown.extensions.nl2br',
                'markdown.extensions.sane_lists'
            ]
        )
        
        # Wrap in HTML template
        html_template = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        @page {{
            size: A4;
            margin: 2cm;
        }}
        body {{
            font-family: 'DejaVu Sans', Arial, sans-serif;
            font-size: 11pt;
            line-height: 1.6;
            color: #333;
        }}
        h1 {{
            font-size: 24pt;
            color: #2c3e50;
            border-bottom: 2px solid #3498db;
            padding-bottom: 10px;
            margin-top: 20px;
        }}
        h2 {{
            font-size: 18pt;
            color: #34495e;
            margin-top: 18px;
            border-bottom: 1px solid #bdc3c7;
            padding-bottom: 5px;
        }}
        h3 {{
            font-size: 14pt;
            color: #555;
            margin-top: 15px;
        }}
        h4 {{
            font-size: 12pt;
            color: #666;
            margin-top: 12px;
        }}
        p {{
            margin: 10px 0;
            text-align: justify;
        }}
        /* Math styling */
        em {{
            font-style: italic;
        }}
        code {{
            background-color: #f4f4f4;
            padding: 2px 5px;
            border-radius: 3px;
            font-family: 'DejaVu Sans Mono', Consolas, monospace;
            font-size: 10pt;
        }}
        pre {{
            background-color: #f8f8f8;
            border: 1px solid #ddd;
            border-radius: 5px;
            padding: 10px;
            overflow-x: auto;
            font-size: 9pt;
        }}
        pre code {{
            background: none;
            padding: 0;
        }}
        table {{
            border-collapse: collapse;
            width: 100%;
            margin: 15px 0;
        }}
        th, td {{
            border: 1px solid #ddd;
            padding: 8px;
            text-align: left;
        }}
        th {{
            background-color: #3498db;
            color: white;
            font-weight: bold;
        }}
        tr:nth-child(even) {{
            background-color: #f9f9f9;
        }}
        blockquote {{
            border-left: 4px solid #3498db;
            margin: 15px 0;
            padding: 10px 20px;
            background-color: #f9f9f9;
            font-style: italic;
        }}
        ul, ol {{
            margin: 10px 0 10px 20px;
        }}
        li {{
            margin: 5px 0;
        }}
        hr {{
            border: none;
            border-top: 1px solid #ddd;
            margin: 20px 0;
        }}
        img {{
            max-width: 100%;
            height: auto;
        }}
        {css or ''}
    </style>
</head>
<body>
{html_content}
</body>
</html>
"""
        
        # Configure fonts
        font_config = FontConfiguration()
        
        # Convert HTML to PDF
        html = HTML(string=html_template)
        html.write_pdf(
            pdf_path,
            font_config=font_config
        )
        
        print(f"✅ PDF created successfully: {pdf_path}")
        return True
        
    except Exception as e:
        print(f"❌ PDF conversion failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def convert_md_string_to_pdf(
    md_string: str,
    pdf_path: str,
    css: Optional[str] = None
) -> bool:
    """
    Convert markdown string to PDF.
    
    Args:
        md_string: Markdown content as string
        pdf_path: Path to output PDF file
        css: Optional CSS string for styling
        
    Returns:
        True if successful, False otherwise
    """
    try:
        # Create temporary markdown file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False, encoding='utf-8') as tmp:
            tmp.write(md_string)
            tmp_path = tmp.name
        
        # Convert to PDF
        result = convert_md_to_pdf(tmp_path, pdf_path, css)
        
        # Clean up temp file
        try:
            os.unlink(tmp_path)
        except:
            pass
        
        return result
        
    except Exception as e:
        print(f"❌ PDF conversion failed: {e}")
        return False


def quiz_to_markdown(quiz_data: dict) -> str:
    """
    Convert quiz JSON to markdown format.
    
    Args:
        quiz_data: Quiz data dictionary with metadata and questions
        
    Returns:
        Markdown string representation of the quiz
    """
    md_lines = []
    
    # Title and metadata
    metadata = quiz_data.get('metadata', {})
    topic = metadata.get('topic', 'Quiz')
    generated_at = metadata.get('generated_at', 'N/A')
    total_questions = quiz_data.get('total_questions', 0)
    
    md_lines.append(f"# Quiz: {topic}\n")
    md_lines.append(f"**Generated:** {generated_at}  ")
    md_lines.append(f"**Total Questions:** {total_questions}\n")
    md_lines.append("---\n")
    
    # Questions
    questions = quiz_data.get('questions', [])
    for idx, q in enumerate(questions, 1):
        md_lines.append(f"## Question {idx}\n")
        
        # Question text
        question_text = q.get('question', '')
        md_lines.append(f"**{question_text}**\n")
        
        # Options - handle both dict and list formats
        options = q.get('options', {})
        correct_answer = q.get('correct_answer', '') or q.get('correct_option', '')
        
        if isinstance(options, dict):
            # Options are in dict format: {"A": "text", "B": "text", ...}
            for opt_label in sorted(options.keys()):
                opt_text = options[opt_label]
                # Mark correct answer with ✓
                marker = " ✓" if opt_label == correct_answer else ""
                md_lines.append(f"{opt_label}. {opt_text}{marker}\n")
        elif isinstance(options, list):
            # Options are in list format: [{"option": "A", "text": "..."}, ...] or ["A. text", ...]
            for opt in options:
                if isinstance(opt, dict):
                    opt_label = opt.get('option', '')
                    opt_text = opt.get('text', '')
                elif isinstance(opt, str):
                    # Handle string format "A. text"
                    parts = opt.split('. ', 1)
                    opt_label = parts[0] if parts else ''
                    opt_text = parts[1] if len(parts) > 1 else opt
                else:
                    continue
                
                # Mark correct answer with ✓
                marker = " ✓" if opt_label == correct_answer else ""
                md_lines.append(f"{opt_label}. {opt_text}{marker}\n")
        
        md_lines.append("")  # Blank line
        
        # Explanation
        explanation = q.get('explanation', '')
        if explanation:
            md_lines.append(f"**Explanation:** {explanation}\n")
        
        # Source information
        objective_title = q.get('objective_title', '')
        sub_objective_text = q.get('sub_objective_text', '')
        
        if objective_title or sub_objective_text:
            md_lines.append(f"**Topic:** {objective_title}")
            if sub_objective_text:
                md_lines.append(f" - {sub_objective_text}")
            md_lines.append("\n")
        
        md_lines.append("---\n")
    
    return "\n".join(md_lines)


def convert_quiz_to_pdf(
    quiz_data: dict,
    pdf_path: str,
    markdown_path: Optional[str] = None,
    css: Optional[str] = None
) -> bool:
    """
    Convert quiz JSON to PDF (with optional markdown file).
    
    Args:
        quiz_data: Quiz data dictionary
        pdf_path: Path to output PDF file
        markdown_path: Optional path to save markdown file
        css: Optional CSS string for styling
        
    Returns:
        True if successful, False otherwise
    """
    try:
        # Convert quiz to markdown
        md_content = quiz_to_markdown(quiz_data)
        
        # Save markdown if path provided
        if markdown_path:
            with open(markdown_path, 'w', encoding='utf-8') as f:
                f.write(md_content)
            print(f"📄 Markdown saved: {markdown_path}")
        
        # Convert to PDF
        result = convert_md_string_to_pdf(md_content, pdf_path, css)
        
        return result
        
    except Exception as e:
        print(f"❌ Quiz to PDF conversion failed: {e}")
        import traceback
        traceback.print_exc()
        return False
