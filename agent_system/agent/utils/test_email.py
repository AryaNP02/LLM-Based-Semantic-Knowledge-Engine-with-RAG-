"""
Test script for email sending functionality with SendGrid

Tests the EmailSender class with various scenarios.
Configure SendGrid API key via environment variables before running.
"""

import os
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')))

from sme.agent.utils.email_sender import EmailSender


def print_separator():
    """Print a visual separator."""
    print("\n" + "=" * 70 + "\n")


def test_email_configuration():
    """Test 1: Check email configuration."""
    print("TEST 1: Email Configuration")
    print("-" * 70)
    
    sender = EmailSender()
    
    print(f"SendGrid API Key: {'*' * 20 if sender.api_key else 'Not set'}")
    print(f"From Email: {sender.from_email}")
    print(f"Enabled: {sender.enabled}")
    
    if not sender.enabled:
        print("\n⚠️  Email is NOT configured!")
        print("Set the following environment variables:")
        print("  export SENDGRID_API_KEY='your-sendgrid-api-key'")
        print("  export FROM_EMAIL='verified-sender@yourdomain.com'")
        print("\nTo get SendGrid API Key:")
        print("  1. Sign up at https://sendgrid.com (free tier: 100 emails/day)")
        print("  2. Go to Settings → API Keys")
        print("  3. Create API Key with 'Mail Send' permissions")
        print("  4. Verify your sender email at Settings → Sender Authentication")
        return False
    
    print("\n✅ Email is configured and ready")
    return True


def test_simple_email(sender: EmailSender, recipient: str):
    """Test 2: Send a simple plain text email."""
    print("TEST 2: Simple Plain Text Email")
    print("-" * 70)
    
    subject = "Test Email from LMA System"
    body = """Hello,

This is a test email from the LMA (Learning Management Automation) system.

If you received this email, the email functionality is working correctly!

Best regards,
LMA Test Suite
"""
    
    print(f"Sending to: {recipient}")
    print(f"Subject: {subject}")
    
    success = sender.send_email(
        to_email=recipient,
        subject=subject,
        body=body
    )
    
    if success:
        print("✅ Simple email sent successfully")
    else:
        print("❌ Failed to send simple email")
    
    return success


def test_html_email(sender: EmailSender, recipient: str):
    """Test 3: Send an email with HTML content."""
    print("TEST 3: HTML Email")
    print("-" * 70)
    
    subject = "Test HTML Email from LMA System"
    
    plain_body = """Hello,

This is a test HTML email from the LMA system.

If you see formatted content, HTML rendering is working!

Best regards,
LMA Test Suite
"""
    
    html_body = """
    <html>
    <body>
        <h2 style="color: #2563eb;">Hello from LMA System!</h2>
        <p>This is a <strong>test HTML email</strong> from the LMA (Learning Management Automation) system.</p>
        <ul>
            <li>HTML rendering: ✅</li>
            <li>Styling: ✅</li>
            <li>Lists: ✅</li>
        </ul>
        <p style="color: #16a34a;">If you see this formatted content, HTML rendering is working correctly!</p>
        <hr>
        <p><em>Best regards,<br>LMA Test Suite</em></p>
    </body>
    </html>
    """
    
    print(f"Sending to: {recipient}")
    print(f"Subject: {subject}")
    
    success = sender.send_email(
        to_email=recipient,
        subject=subject,
        body=plain_body,
        html_body=html_body
    )
    
    if success:
        print("✅ HTML email sent successfully")
    else:
        print("❌ Failed to send HTML email")
    
    return success


def test_email_with_attachment(sender: EmailSender, recipient: str):
    """Test 4: Send an email with a text file attachment."""
    print("TEST 4: Email with Attachment")
    print("-" * 70)
    
    # Create a temporary test file
    test_file = "test_attachment.txt"
    with open(test_file, 'w') as f:
        f.write("This is a test attachment from LMA email test suite.\n")
        f.write("If you received this file, attachments are working!\n")
    
    subject = "Test Email with Attachment"
    body = """Hello,

This email includes a test attachment.

Please check if the attachment (test_attachment.txt) is present.

Best regards,
LMA Test Suite
"""
    
    print(f"Sending to: {recipient}")
    print(f"Subject: {subject}")
    print(f"Attachment: {test_file}")
    
    success = sender.send_email(
        to_email=recipient,
        subject=subject,
        body=body,
        attachments=[test_file]
    )
    
    # Clean up
    if os.path.exists(test_file):
        os.remove(test_file)
        print(f"Cleaned up: {test_file}")
    
    if success:
        print("✅ Email with attachment sent successfully")
    else:
        print("❌ Failed to send email with attachment")
    
    return success


def test_module_results_email(sender: EmailSender, recipient: str):
    """Test 5: Send module results email (simulated)."""
    print("TEST 5: Module Results Email (Simulated)")
    print("-" * 70)
    
    # Create a simulated module markdown file
    module_file = "test_module.md"
    with open(module_file, 'w') as f:
        f.write("# Test Learning Module\n\n")
        f.write("## Introduction\n\n")
        f.write("This is a simulated learning module for testing.\n\n")
        f.write("## Content\n\n")
        f.write("- Topic 1: Understanding the basics\n")
        f.write("- Topic 2: Advanced concepts\n")
    
    print(f"Sending to: {recipient}")
    print(f"Topic: Test Learning Module")
    print(f"Attachment: {module_file}")
    
    success = sender.send_module_results(
        to_email=recipient,
        topic="Test Learning Module",
        markdown_file=module_file
    )
    
    # Clean up
    if os.path.exists(module_file):
        os.remove(module_file)
        print(f"Cleaned up: {module_file}")
    
    if success:
        print("✅ Module results email sent successfully")
    else:
        print("❌ Failed to send module results email")
    
    return success


def test_learning_objectives_email(sender: EmailSender, recipient: str):
    """Test 6: Send learning objectives email."""
    print("TEST 6: Learning Objectives Email")
    print("-" * 70)
    
    objectives = [
        {
            "title": "Understand Neural Networks",
            "description": "Learn the basic architecture and components of neural networks"
        },
        {
            "title": "Implement Backpropagation",
            "description": "Master the algorithm for training neural networks"
        },
        {
            "title": "Apply Deep Learning",
            "description": "Use deep learning for real-world problems"
        }
    ]
    
    print(f"Sending to: {recipient}")
    print(f"Topic: Neural Networks")
    print(f"Objectives: {len(objectives)}")
    
    success = sender.send_learning_objectives(
        to_email=recipient,
        topic="Neural Networks",
        objectives=objectives
    )
    
    if success:
        print("✅ Learning objectives email sent successfully")
    else:
        print("❌ Failed to send learning objectives email")
    
    return success


def main():
    """Run all email tests."""
    print("=" * 70)
    print("LMA EMAIL SENDER TEST SUITE (SendGrid)")
    print("=" * 70)
    print()
    
    # Get recipient email
    recipient = input("Enter recipient email address for testing: ").strip()
    
    if not recipient or '@' not in recipient:
        print("❌ Invalid email address")
        return
    
    print(f"\nTests will be sent to: {recipient}")
    print()
    
    # Test 1: Configuration
    print_separator()
    if not test_email_configuration():
        print("\n❌ Email is not configured. Please set environment variables.")
        print("\nQuick Setup:")
        print("  1. Install SendGrid: pip install sendgrid")
        print("  2. Get API key from https://app.sendgrid.com/settings/api_keys")
        print("  3. Verify sender at https://app.sendgrid.com/settings/sender_auth")
        print("  4. Set environment variables and run again")
        print("\nExiting...")
        return
    
    sender = EmailSender()
    
    # Run all tests
    results = {}
    
    print_separator()
    results['simple'] = test_simple_email(sender, recipient)
    
    print_separator()
    results['html'] = test_html_email(sender, recipient)
    
    print_separator()
    results['attachment'] = test_email_with_attachment(sender, recipient)
    
    print_separator()
    results['module'] = test_module_results_email(sender, recipient)
    
    print_separator()
    results['objectives'] = test_learning_objectives_email(sender, recipient)
    
    # Summary
    print_separator()
    print("TEST SUMMARY")
    print("-" * 70)
    
    total = len(results)
    passed = sum(1 for v in results.values() if v)
    
    for test_name, result in results.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{test_name.capitalize():20s} {status}")
    
    print()
    print(f"Total Tests: {total}")
    print(f"Passed: {passed}")
    print(f"Failed: {total - passed}")
    print()
    
    if passed == total:
        print("🎉 All tests passed!")
    else:
        print(f"⚠️  {total - passed} test(s) failed")
    
    print_separator()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n⚠️  Tests interrupted by user")
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
