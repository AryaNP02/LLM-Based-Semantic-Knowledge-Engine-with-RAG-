"""
Email Utility for Agent

Sends results (PDFs, module content, quiz results) to users via email.
Uses SendGrid API for reliable email delivery.
"""

import os
from typing import List, Optional, Dict, Any
from pathlib import Path
from loguru import logger

try:
    from sendgrid import SendGridAPIClient
    from sendgrid.helpers.mail import Mail, Attachment, FileContent, FileName, FileType, Disposition
    import base64
    SENDGRID_AVAILABLE = True
except ImportError:
    SENDGRID_AVAILABLE = False
    logger.warning("SendGrid not installed. Run: pip install sendgrid")


class EmailSender:
    """Handle email sending for agent results using SendGrid."""
    
    def __init__(self, config: Dict[str, Any] = None):
        """
        Initialize email sender with SendGrid.
        
        Args:
            config: Configuration dict with SendGrid settings
        """
        if not SENDGRID_AVAILABLE:
            logger.error("SendGrid library not available. Install with: pip install sendgrid")
            self.enabled = False
            return
        
        self.config = config or {}
        
        # SendGrid Configuration (from environment or config)
        self.api_key = self.config.get("sendgrid_api_key", os.getenv("SENDGRID_API_KEY", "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"))
        self.from_email = self.config.get("from_email", os.getenv("FROM_EMAIL", "prasoonaltier5050@gmail.com"))
        
        # Check if email is configured
        self.enabled = bool(self.api_key and self.from_email)
        
        if not self.enabled:
            logger.warning("Email functionality disabled (SendGrid credentials not configured)")
            logger.info("Set SENDGRID_API_KEY and FROM_EMAIL environment variables to enable email")
        else:
            self.client = SendGridAPIClient(self.api_key)
            logger.info(f"Email sender initialized with SendGrid (from: {self.from_email})")
    
    def send_email(
        self,
        to_email: str,
        subject: str,
        body: str,
        attachments: Optional[List[str]] = None,
        html_body: Optional[str] = None
    ) -> bool:
        """
        Send email with optional attachments using SendGrid.
        
        Args:
            to_email: Recipient email address
            subject: Email subject
            body: Plain text body
            attachments: List of file paths to attach
            html_body: Optional HTML version of body
            
        Returns:
            True if sent successfully, False otherwise
        """
        if not self.enabled:
            logger.warning("Email not sent: Email functionality is disabled")
            return False
        
        try:
            # Create message
            message = Mail(
                from_email=self.from_email,
                to_emails=to_email,
                subject=subject,
                plain_text_content=body,
                html_content=html_body or body
            )
            
            # Add attachments
            if attachments:
                for filepath in attachments:
                    if os.path.exists(filepath):
                        with open(filepath, 'rb') as f:
                            file_data = f.read()
                            encoded_file = base64.b64encode(file_data).decode()
                        
                        attached_file = Attachment(
                            FileContent(encoded_file),
                            FileName(os.path.basename(filepath)),
                            FileType(self._get_mime_type(filepath)),
                            Disposition('attachment')
                        )
                        message.add_attachment(attached_file)
                        logger.debug(f"Attached file: {os.path.basename(filepath)}")
                    else:
                        logger.warning(f"Attachment not found: {filepath}")
            
            # Send email
            response = self.client.send(message)
            
            if response.status_code in [200, 201, 202]:
                logger.info(f"✅ Email sent to {to_email}: {subject}")
                return True
            else:
                logger.error(f"SendGrid returned status {response.status_code}")
                return False
            
        except Exception as e:
            logger.error(f"Failed to send email to {to_email}: {e}")
            return False
    
    def _get_mime_type(self, filepath: str) -> str:
        """Get MIME type for file."""
        ext = Path(filepath).suffix.lower()
        mime_types = {
            '.pdf': 'application/pdf',
            '.md': 'text/markdown',
            '.txt': 'text/plain',
            '.json': 'application/json',
            '.html': 'text/html',
            '.zip': 'application/zip',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
        }
        return mime_types.get(ext, 'application/octet-stream')
    
    def send_module_results(
        self,
        to_email: str,
        topic: str,
        pdf_file: Optional[str] = None,
        markdown_file: Optional[str] = None
    ) -> bool:
        """
        Send module generation results.
        
        Args:
            to_email: Recipient email
            topic: Module topic
            pdf_file: Path to generated PDF
            markdown_file: Path to markdown file
            
        Returns:
            True if sent successfully
        """
        subject = f"Learning Module: {topic}"
        
        body = f"""Hello,

Your learning module on "{topic}" has been generated successfully!

This email contains the generated learning materials as attachments.

Best regards,
LMA Learning Assistant
"""
        
        attachments = []
        if pdf_file and os.path.exists(pdf_file):
            attachments.append(pdf_file)
        if markdown_file and os.path.exists(markdown_file):
            attachments.append(markdown_file)
        
        if not attachments:
            logger.warning("No files to attach for module email")
            return False
        
        return self.send_email(to_email, subject, body, attachments)
    
    def send_quiz_results(
        self,
        to_email: str,
        topic: str,
        pdf_file: Optional[str] = None,
        num_questions: int = 0
    ) -> bool:
        """
        Send quiz generation results.
        
        Args:
            to_email: Recipient email
            topic: Quiz topic
            pdf_file: Path to generated quiz PDF
            num_questions: Number of questions
            
        Returns:
            True if sent successfully
        """
        subject = f"Quiz: {topic}"
        
        body = f"""Hello,

Your quiz on "{topic}" has been generated successfully!

Questions: {num_questions}

The quiz is attached as a PDF.

Best regards,
LMA Learning Assistant
"""
        
        attachments = [pdf_file] if pdf_file and os.path.exists(pdf_file) else []
        
        if not attachments:
            logger.warning("No quiz PDF to attach")
            return False
        
        return self.send_email(to_email, subject, body, attachments)
    
    def send_learning_objectives(
        self,
        to_email: str,
        topic: str,
        objectives: List[Dict[str, Any]]
    ) -> bool:
        """
        Send learning objectives as email.
        
        Args:
            to_email: Recipient email
            topic: Topic
            objectives: List of learning objectives
            
        Returns:
            True if sent successfully
        """
        subject = f"Learning Objectives: {topic}"
        
        body = f"""Hello,

Here are the learning objectives for "{topic}":

"""
        
        for i, obj in enumerate(objectives, 1):
            title = obj.get('title', f"Objective {i}")
            description = obj.get('description', '')
            body += f"{i}. {title}\n"
            if description:
                body += f"   {description}\n"
            body += "\n"
        
        body += """
Best regards,
LMA Learning Assistant
"""
        
        return self.send_email(to_email, subject, body)


# Singleton instance
_email_sender = None

def get_email_sender(config: Dict[str, Any] = None) -> EmailSender:
    """Get or create email sender singleton."""
    global _email_sender
    if _email_sender is None:
        _email_sender = EmailSender(config)
    return _email_sender
