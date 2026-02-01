"""
IMAP Email Reader with Smart PO Detection
Reads emails, classifies them, and processes only PO-related emails
"""

import os
import re
import email
import imaplib
from email.header import decode_header
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
from dotenv import load_dotenv
import json
import requests  # for Ollama API

load_dotenv()

class EmailReader:
    """
    Email reader with smart PO detection
    Features:
    - IMAP connection to Gmail/Outlook
    - Subject-based PO classification
    - Body text extraction
    - Attachment handling (PDF, DOCX, images)
    - Only processes emails containing Purchase Orders
    """
    def __init__(
        self,
        email_address: str = None,
        password: str = None,
        imap_server: str = None
    ):
        self.email_address = email_address or os.getenv("EMAIL_ADDRESS")
        self.password = password or os.getenv("EMAIL_PASSWORD")
        self.imap_server = imap_server or os.getenv("IMAP_SERVER", "imap.gmail.com")
        self.connection = None
        self.attachment_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "data",
            "attachments"
        )
        os.makedirs(self.attachment_dir, exist_ok=True)
        self.po_keywords = [
            "purchase order", "po number", "po#", "p.o.",
            "order", "requisition", "procurement request",
            "quotation request", "rfq", "order confirmation"
        ]
        self.supported_extensions = ['.pdf', '.docx', '.doc', '.jpg', '.jpeg', '.png', '.bmp']
        self.use_llm_classification = os.getenv("USE_LLM_CLASSIFICATION", "false").lower() == "true"
        self.ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "llama3.2")
        # Senders to always ignore (newsletters, marketing, etc.)
        # Expanded sender blacklist
        self.ignored_sender_patterns = [
            "noreply@", "no-reply@", "newsletter@", "digest@", 
            "marketing@", "notifications@", "notification@",
            "support@", "hello@", "info@", "updates@",
            # Specific domains to ignore
            "groww", "zerodha", "upstox", "zype", "getzype",
            "codepen", "github", "medium", "substack", 
            "linkedin", "twitter", "facebook", "google",
            "amazon.in", "flipkart", "swiggy", "zomato",
        ]
        # Strong negative signals - if present, almost certainly NOT a PO
        self.strong_negative_keywords = [
            "unsubscribe", "manage preferences", "email preferences",
            "view in browser", "click here", "opt out",
            "you are receiving this", "update your preferences",
            # Financial spam
            "eligible for", "loan", "credit score", "emi", "cashback",
            "lakh", "crore", "investment", "mutual fund", "stock",
            # Newsletters
            "digest", "newsletter", "weekly", "daily roundup",
            # Verification/account emails  
            "verify your", "confirm your", "reset password",
            "otp", "one time password", "verification code",
            # Marketing
            "limited time", "offer", "discount", "sale", "deal",
            "free trial", "subscribe", "join now",
        ]
        # ONLY these indicate a real PO - must be specific
        self.strong_po_indicators = [
            "purchase order",
            "po number",
            "po#",
            "po no",
            "po:",
            "p.o. number",
            "p.o. #",
        ]
        # Secondary indicators - need 2+ of these WITH a PO indicator
        self.po_context_indicators = [
            "vendor code", "vendor id", "supplier code",
            "delivery date", "delivery address", 
            "payment terms", "net 30", "net 60",
            "unit price", "line item", "item code",
            "bill to", "ship to", "sold to",
            "tax amount", "grand total", "subtotal",
            "quantity ordered", "qty ordered",
            "material code", "part number", "sku",
            "requisition", "indent number",
        ]

    def connect(self) -> bool:
        if not self.email_address or not self.password:
            raise ValueError("Email credentials not configured. Set EMAIL_ADDRESS and EMAIL_PASSWORD in .env")
        try:
            self.connection = imaplib.IMAP4_SSL(self.imap_server)
            self.connection.login(self.email_address, self.password)
            return True
        except Exception as e:
            raise ConnectionError(f"Failed to connect to email: {str(e)}")

    def disconnect(self):
        if self.connection:
            try:
                self.connection.logout()
            except:
                pass
            self.connection = None

    def _decode_header_value(self, header_value: str) -> str:
        if not header_value:
            return ""
        decoded_parts = decode_header(header_value)
        result = ""
        for content, charset in decoded_parts:
            if isinstance(content, bytes):
                try:
                    result += content.decode(charset or 'utf-8', errors='ignore')
                except:
                    result += content.decode('utf-8', errors='ignore')
            else:
                result += content
        return result

    def _classify_with_ollama(self, subject: str, body: str) -> Tuple[bool, float, str]:
        """Use local LLM for ambiguous cases"""
        prompt = f"""Analyze this email and determine if it's related to a Purchase Order (PO).

Subject: {subject}

Body (first 500 chars): {body[:500]}

Respond with ONLY a JSON object:
{{"is_po": true/false, "confidence": 0.0-1.0, "reason": "brief explanation"}}"""
        try:
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                json={
                    "model": self.ollama_model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json"
                },
                timeout=30
            )
            result = response.json()
            parsed = json.loads(result["response"])
            return parsed["is_po"], parsed["confidence"], parsed["reason"]
        except Exception as e:
            # Fallback to keyword method
            return self._is_po_related_keywords(subject, body)

    def _is_po_related_keywords(self, subject: str, body: str) -> Tuple[bool, float, str]:
        text = (subject + " " + body).lower()
        matches = []
        for keyword in self.po_keywords:
            if keyword in text:
                matches.append(keyword)
        subject_lower = subject.lower()
        strong_match = any(kw in subject_lower for kw in [
            "purchase order", "po number", "po#", "p.o."
        ])
        if strong_match:
            return True, 0.95, f"Strong PO indicator in subject"
        elif len(matches) >= 3:
            return True, 0.8, f"Multiple PO keywords found: {', '.join(matches[:3])}"
        elif len(matches) >= 1:
            return True, 0.5, f"PO keyword found: {matches[0]}"
        elif "order" in subject_lower:
            return True, 0.4, "Subject contains 'order'"
        return False, 0.1, "No PO indicators found"

    def _is_po_related(self, subject: str, body: str, sender: str) -> Tuple[bool, float, str]:
        """Strict PO detection - minimizes false positives"""
        sender_lower = sender.lower()
        subject_lower = subject.lower()
        # Limit body analysis to first 2000 chars (avoid footer noise)
        body_trimmed = body[:2000].lower()
        text = subject_lower + " " + body_trimmed
        # ===== STEP 1: Sender blacklist =====
        for pattern in self.ignored_sender_patterns:
            if pattern in sender_lower:
                return False, 0.0, f"Blocked sender pattern: {pattern}"
        # ===== STEP 2: Strong negative signals =====
        negative_count = sum(1 for kw in self.strong_negative_keywords if kw in text)
        if negative_count >= 2:
            return False, 0.0, f"Marketing/spam signals detected ({negative_count} found)"

        # ===== Standalone 'PO' in subject (word boundary) =====
        if re.search(r'\bPO\b', subject, re.IGNORECASE):
            for pattern in self.ignored_sender_patterns:
                if pattern in sender_lower:
                    return False, 0.0, f"Blocked sender: {pattern}"
            return True, 0.9, "Standalone 'PO' found in subject"

        # ===== STEP 3: Look for strong PO indicators =====
        strong_matches = [kw for kw in self.strong_po_indicators if kw in text]
        if strong_matches:
            # Strong indicator in SUBJECT = very high confidence
            if any(kw in subject_lower for kw in strong_matches):
                return True, 0.95, f"Strong PO indicator in subject: '{strong_matches[0]}'"
            # Strong indicator in body = high confidence
            return True, 0.85, f"Strong PO indicator found: '{strong_matches[0]}'"
        # ===== STEP 4: Check for contextual evidence =====
        context_matches = [kw for kw in self.po_context_indicators if kw in text]
        # Need at least 3 context indicators without a strong PO keyword
        if len(context_matches) >= 3:
            # But reject if ANY negative signal present
            if negative_count >= 1:
                return False, 0.1, f"Context found but negative signals present"
            return True, 0.6, f"Multiple PO context indicators: {', '.join(context_matches[:3])}"
        # ===== STEP 5: Not a PO =====
        return False, 0.0, "No PO indicators found"

    def _extract_body(self, msg) -> Tuple[str, str]:
        text_body = ""
        html_body = ""
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition", ""))
                if "attachment" in content_disposition:
                    continue
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or 'utf-8'
                        decoded = payload.decode(charset, errors='ignore')
                        if content_type == "text/plain":
                            text_body += decoded
                        elif content_type == "text/html":
                            html_body += decoded
                except:
                    pass
        else:
            try:
                payload = msg.get_payload(decode=True)
                if payload:
                    charset = msg.get_content_charset() or 'utf-8'
                    text_body = payload.decode(charset, errors='ignore')
            except:
                pass
        return text_body.strip(), html_body.strip()

    def _get_attachments(self, msg) -> List[Dict[str, Any]]:
        attachments = []
        if not msg.is_multipart():
            return attachments
        for part in msg.walk():
            content_disposition = str(part.get("Content-Disposition", ""))
            if "attachment" not in content_disposition:
                continue
            filename = part.get_filename()
            if not filename:
                continue
            filename = self._decode_header_value(filename)
            ext = Path(filename).suffix.lower()
            if ext not in self.supported_extensions:
                continue
            try:
                payload = part.get_payload(decode=True)
                if payload:
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    safe_filename = f"{timestamp}_{filename}"
                    filepath = os.path.join(self.attachment_dir, safe_filename)
                    with open(filepath, 'wb') as f:
                        f.write(payload)
                    attachments.append({
                        "filename": filename,
                        "saved_path": filepath,
                        "extension": ext,
                        "size": len(payload)
                    })
            except Exception as e:
                attachments.append({
                    "filename": filename,
                    "error": str(e)
                })
        return attachments

    def fetch_emails(
        self,
        folder: str = "INBOX",
        unread_only: bool = True,
        limit: int = 50,
        po_only: bool = True
    ) -> List[Dict[str, Any]]:
        if not self.connection:
            self.connect()
        self.connection.select(folder)
        criteria = "(UNSEEN)" if unread_only else "ALL"
        _, message_numbers = self.connection.search(None, criteria)
        email_ids = message_numbers[0].split()
        email_ids = email_ids[-limit:] if len(email_ids) > limit else email_ids
        emails = []
        for email_id in email_ids:
            try:
                _, msg_data = self.connection.fetch(email_id, "(RFC822)")
                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)
                subject = self._decode_header_value(msg["Subject"])
                sender = self._decode_header_value(msg["From"])
                date_str = msg["Date"]
                message_id = msg["Message-ID"]
                text_body, html_body = self._extract_body(msg)
                is_po, confidence, reason = self._is_po_related(subject, text_body, sender)
                if po_only and not is_po:
                    continue
                attachments = self._get_attachments(msg)
                email_data = {
                    "email_id": email_id.decode(),
                    "message_id": message_id,
                    "subject": subject,
                    "sender": sender,
                    "date": date_str,
                    "body_text": text_body,
                    "body_html": html_body,
                    "is_po_detected": is_po,
                    "po_confidence": confidence,
                    "po_detection_reason": reason,
                    "attachments": attachments,
                    "attachment_count": len(attachments),
                    "has_supported_attachments": any(
                        a.get("extension") in self.supported_extensions 
                        for a in attachments
                    )
                }
                emails.append(email_data)
            except Exception as e:
                emails.append({
                    "email_id": email_id.decode(),
                    "error": str(e)
                })
        return emails

    def fetch_new_po_emails(self) -> List[Dict[str, Any]]:
        return self.fetch_emails(
            unread_only=True,
            po_only=True
        )

    def mark_as_read(self, email_id: str):
        if self.connection:
            self.connection.store(email_id.encode(), '+FLAGS', '\\Seen')

    def mark_as_unread(self, email_id: str):
        if self.connection:
            self.connection.store(email_id.encode(), '-FLAGS', '\\Seen')


class EmailSender:
    """
    SMTP Email Sender for replies with attachments
    """
    
    def __init__(
        self,
        email_address: str = None,
        password: str = None,
        smtp_server: str = None,
        smtp_port: int = None
    ):
        self.email_address = email_address or os.getenv("EMAIL_ADDRESS")
        self.password = password or os.getenv("EMAIL_PASSWORD")
        self.smtp_server = smtp_server or os.getenv("SMTP_SERVER", "smtp.gmail.com")
        self.smtp_port = smtp_port or int(os.getenv("SMTP_PORT", "587"))
    
    def send_reply(
        self,
        to_email: str,
        subject: str,
        body: str,
        attachment_path: str = None,
        original_message_id: str = None,
        cc: str = None
    ) -> Dict[str, Any]:
        """
        Send an email reply with optional attachment
        
        Args:
            to_email: Recipient email address
            subject: Email subject
            body: Email body text
            attachment_path: Path to PDF invoice or other attachment
            original_message_id: Message-ID to reply to (for threading)
            cc: CC email address
            
        Returns:
            Dict with success status and message
        """
        import smtplib
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        from email.mime.base import MIMEBase
        from email import encoders
        
        if not self.email_address or not self.password:
            return {"success": False, "error": "Email credentials not configured"}
        
        try:
            # Create message
            msg = MIMEMultipart()
            msg['From'] = self.email_address
            msg['To'] = to_email
            msg['Subject'] = subject
            
            if cc:
                msg['Cc'] = cc
            
            # For threading - reply to original message
            if original_message_id:
                msg['In-Reply-To'] = original_message_id
                msg['References'] = original_message_id
            
            # Body
            msg.attach(MIMEText(body, 'plain'))
            
            # Attachment
            if attachment_path and os.path.exists(attachment_path):
                with open(attachment_path, 'rb') as attachment:
                    part = MIMEBase('application', 'octet-stream')
                    part.set_payload(attachment.read())
                    encoders.encode_base64(part)
                    
                    filename = os.path.basename(attachment_path)
                    part.add_header(
                        'Content-Disposition',
                        f'attachment; filename= {filename}'
                    )
                    msg.attach(part)
            
            # Send via SMTP
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.email_address, self.password)
                
                recipients = [to_email]
                if cc:
                    recipients.append(cc)
                
                server.sendmail(self.email_address, recipients, msg.as_string())
            
            return {
                "success": True,
                "message": f"Email sent to {to_email}",
                "attachment": os.path.basename(attachment_path) if attachment_path else None
            }
            
        except Exception as e:
            return {"success": False, "error": str(e)}


def get_email_reader() -> EmailReader:
    return EmailReader()


def get_email_sender() -> EmailSender:
    return EmailSender()


if __name__ == "__main__":
    print("Email Reader initialized. Fetching PO-related emails...")
    reader = EmailReader()
    reader.connect()
    # For testing: fetch ALL emails (including read ones)
    po_emails = reader.fetch_emails(
        unread_only=False,  # Include already-read emails
        po_only=True,
        limit=20
    )
    for email in po_emails:
        print(f"PO Detected: {email['subject']}")
        print(f"   From: {email['sender']}")
        print(f"   Confidence: {email['po_confidence']}")
        print(f"   Attachments: {len(email['attachments'])}")
        print()
    reader.disconnect()
    print(f"Total PO-related emails found: {len(po_emails)}")

