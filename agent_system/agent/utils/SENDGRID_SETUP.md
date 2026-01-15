# Email Setup Guide - SendGrid

This guide explains how to set up SendGrid for email functionality in the LMA system.

## Why SendGrid?

- Free tier: 100 emails/day (sufficient for testing and small deployments)
- No app passwords needed
- Better deliverability than Gmail
- Easy to set up
- Enterprise-grade reliability

## Setup Steps

### 1. Create SendGrid Account

1. Go to https://sendgrid.com
2. Click "Start for Free"
3. Sign up with your email
4. Verify your email address

### 2. Get API Key

1. Log in to SendGrid
2. Go to **Settings** → **API Keys** (https://app.sendgrid.com/settings/api_keys)
3. Click **"Create API Key"**
4. Name it: `LMA System`
5. Select **"Restricted Access"**
6. Enable only **"Mail Send"** permission
7. Click **"Create & View"**
8. **Copy the API key** (you won't be able to see it again!)

### 3. Verify Sender Email

SendGrid requires you to verify the email address you'll send from:

1. Go to **Settings** → **Sender Authentication** (https://app.sendgrid.com/settings/sender_auth)
2. Click **"Verify a Single Sender"**
3. Fill in your details:
   - From Name: `LMA Learning System`
   - From Email: Your email address
   - Reply To: Same as from email
   - Company/Organization: Your organization
   - Address/City/Country: Your details
4. Click **"Create"**
5. Check your email and click the verification link
6. Wait for verification (usually instant)

### 4. Install SendGrid Python Library

```bash
pip install sendgrid
```

### 5. Set Environment Variables

**Option 1: Export in terminal (temporary)**
```bash
export SENDGRID_API_KEY='SG.xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'
export FROM_EMAIL='your-verified-email@example.com'
```

**Option 2: Add to .env file (persistent)**

Create or edit `.env` file in `sme/` directory:
```bash
SENDGRID_API_KEY=SG.xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
FROM_EMAIL=your-verified-email@example.com
```

**Option 3: Add to .bashrc/.zshrc (permanent)**
```bash
echo 'export SENDGRID_API_KEY="SG.xxxxx..."' >> ~/.bashrc
echo 'export FROM_EMAIL="your-verified-email@example.com"' >> ~/.bashrc
source ~/.bashrc
```

## Testing

Run the test script:
```bash
cd sme/agent/utils
python test_email.py
```

Enter a recipient email address (can be your own) and it will run 6 tests.

## Troubleshooting

### "Import sendgrid could not be resolved"
```bash
pip install sendgrid
```

### "Email functionality disabled"
Make sure both environment variables are set:
```bash
echo $SENDGRID_API_KEY
echo $FROM_EMAIL
```

### "Sender email not verified"
- Go to SendGrid dashboard
- Settings → Sender Authentication
- Verify your sender email
- Wait for verification to complete

### "API key invalid"
- Create a new API key
- Make sure it has "Mail Send" permission
- Copy it correctly (no extra spaces)

### "Daily email limit exceeded"
- Free tier: 100 emails/day
- Upgrade to paid plan or wait 24 hours

## Usage in Code

```python
from sme.agent.utils.email_sender import EmailSender

sender = EmailSender()

# Send simple email
sender.send_email(
    to_email="user@example.com",
    subject="Test Email",
    body="This is a test email."
)

# Send with attachments
sender.send_email(
    to_email="user@example.com",
    subject="Module Results",
    body="Your learning module is attached.",
    attachments=["path/to/file.pdf"]
)

# Send HTML email
sender.send_email(
    to_email="user@example.com",
    subject="HTML Email",
    body="Plain text version",
    html_body="<h1>HTML Version</h1><p>Styled content</p>"
)
```

## Free Tier Limits

- **100 emails per day**
- **2,000 contacts**
- Single Sender Verification (no custom domain needed)
- 7 days of email activity logs
- 30 days of email statistics

Perfect for development and small-scale deployments!

## Alternative: Domain Authentication (Optional)

For production, you can set up domain authentication:
1. Go to Settings → Sender Authentication → Authenticate Your Domain
2. Follow the DNS setup instructions
3. This improves deliverability and removes "via sendgrid.net" from emails

## Support

- SendGrid Documentation: https://docs.sendgrid.com/
- API Reference: https://docs.sendgrid.com/api-reference/
- Status Page: https://status.sendgrid.com/
