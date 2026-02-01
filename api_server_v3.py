"""
PO Processor - FastAPI Backend v3.2
Added: Auto-scan inbox + Admin dashboard
"""

import os
import re
import json
import sqlite3
import smtplib
import imaplib
import email as email_lib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from email.header import decode_header
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, HTTPException, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn
from dotenv import load_dotenv

load_dotenv()

# =========================================
# Configuration
# =========================================

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
INVOICES_DIR = DATA_DIR / "invoices"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = BASE_DIR / "inventory.db"
ORDERS_DB_PATH = BASE_DIR / "orders.db"
LOG_FILE = DATA_DIR / "debug.log"

INVOICES_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

# Email configuration
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
IMAP_SERVER = os.getenv("IMAP_SERVER", "imap.gmail.com")

# PO-related keywords for subject filtering
# STRICT matching - only clear PO indicators
PO_KEYWORDS = [
    'purchase order',
    'p.o. ',
    'po #',
    'po#',
    'rfq',
    'request for quotation',
]

# =========================================
# Debug Logger
# =========================================

def log(message: str, level: str = "INFO"):
    timestamp = datetime.now().strftime("%H:%M:%S")
    log_entry = f"[{timestamp}] [{level}] {message}"
    print(log_entry)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(log_entry + "\n")
    except:
        pass

# =========================================
# Database Functions
# =========================================

def get_inventory_items() -> List[Dict]:
    if not DB_PATH.exists():
        return []
    try:
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM inventory LIMIT 1000")
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]
    except Exception as e:
        log(f"DB Error: {e}", "ERROR")
        return []

def get_inventory_summary() -> Dict:
    items = get_inventory_items()
    return {"total_items": len(items), "low_stock_items": 0}

# =========================================
# Orders Database Functions
# =========================================

def init_orders_db():
    """Initialize orders tracking database"""
    conn = sqlite3.connect(str(ORDERS_DB_PATH))
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS processed_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT,
            customer_email TEXT,
            po_number TEXT,
            items_count INTEGER,
            total_amount REAL,
            invoice_path TEXT,
            invoice_sent INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def save_order(po_data: Dict, items: List[Dict], invoice_path: str, invoice_sent: bool) -> int:
    """Save processed order to database"""
    init_orders_db()
    total = sum(i.get('quantity', 1) * i.get('unit_price', 0) for i in items)
    
    conn = sqlite3.connect(str(ORDERS_DB_PATH))
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO processed_orders 
        (customer_name, customer_email, po_number, items_count, total_amount, invoice_path, invoice_sent)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        po_data.get('customer_name', 'Unknown'),
        po_data.get('customer_email', ''),
        po_data.get('po_number', 'N/A'),
        len(items),
        total,
        invoice_path,
        1 if invoice_sent else 0
    ))
    order_id = cursor.lastrowid
    conn.commit()
    conn.close()
    log(f"Order saved: ID={order_id}, PO={po_data.get('po_number')}")
    return order_id

def get_all_orders(limit: int = 50) -> List[Dict]:
    """Get all processed orders"""
    init_orders_db()
    conn = sqlite3.connect(str(ORDERS_DB_PATH))
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM processed_orders ORDER BY created_at DESC LIMIT ?', (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def get_order_stats() -> Dict:
    """Get order statistics for dashboard"""
    init_orders_db()
    conn = sqlite3.connect(str(ORDERS_DB_PATH))
    cursor = conn.cursor()
    
    cursor.execute('SELECT COUNT(*) FROM processed_orders')
    total_orders = cursor.fetchone()[0]
    
    cursor.execute('SELECT COUNT(*) FROM processed_orders WHERE invoice_sent = 1')
    invoices_sent = cursor.fetchone()[0]
    
    cursor.execute('SELECT SUM(total_amount) FROM processed_orders')
    total_revenue = cursor.fetchone()[0] or 0
    
    cursor.execute('SELECT COUNT(*) FROM processed_orders WHERE invoice_sent = 0')
    pending = cursor.fetchone()[0]
    
    conn.close()
    return {
        "total_orders": total_orders,
        "invoices_sent": invoices_sent,
        "pending_orders": pending,
        "total_revenue": round(total_revenue, 2)
    }

# =========================================
# IMAP Inbox Functions
# =========================================

def decode_email_header(header):
    """Decode email header properly"""
    if not header:
        return ""
    decoded_parts = decode_header(header)
    result = ""
    for part, encoding in decoded_parts:
        if isinstance(part, bytes):
            result += part.decode(encoding or 'utf-8', errors='ignore')
        else:
            result += part
    return result

def is_po_related(subject: str) -> bool:
    """Check if email subject is PO-related - STRICT matching"""
    if not subject:
        return False
    subject_lower = subject.lower().strip()
    
    # Check for specific keywords/phrases
    for keyword in PO_KEYWORDS:
        if keyword in subject_lower:
            log(f"   ✓ Keyword matched: '{keyword}'")
            return True
    
    # Check for forwarded purchase orders: "Fwd: Purchase order" or "Re: Purchase order"
    if 'purchase' in subject_lower:
        log(f"   ✓ Contains 'purchase'")
        return True
    
    return False

def get_email_body(msg) -> str:
    """Extract email body from message"""
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            if content_type == "text/plain":
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        body = payload.decode('utf-8', errors='ignore')
                        break
                except:
                    pass
    else:
        try:
            payload = msg.get_payload(decode=True)
            if payload:
                body = payload.decode('utf-8', errors='ignore')
        except:
            pass
    return body

def scan_inbox_for_pos(limit: int = 20) -> List[Dict]:
    """Scan inbox for PO-related emails"""
    log(f"Scanning inbox for PO emails (limit: {limit})...")
    
    if not EMAIL_ADDRESS or not EMAIL_PASSWORD:
        log("Email not configured!", "ERROR")
        return []
    
    emails_found = []
    
    try:
        # Connect to IMAP
        mail = imaplib.IMAP4_SSL(IMAP_SERVER)
        mail.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
        mail.select('INBOX')
        
        # Search for recent emails (last 7 days) - not just unread
        # This catches emails that were already read
        from datetime import timedelta
        since_date = (datetime.now() - timedelta(days=7)).strftime('%d-%b-%Y')
        status, messages = mail.search(None, f'SINCE {since_date}')
        if status != 'OK':
            log("Failed to search inbox", "ERROR")
            return []
        
        email_ids = messages[0].split()
        log(f"Found {len(email_ids)} emails from last 7 days")
        
        # IMPORTANT: Reverse to get NEWEST emails first
        email_ids = email_ids[::-1]
        
        # Process up to limit emails (now starting from newest)
        checked_count = 0
        for email_id in email_ids[:limit]:
            try:
                status, msg_data = mail.fetch(email_id, '(RFC822)')
                if status != 'OK':
                    continue
                
                msg = email_lib.message_from_bytes(msg_data[0][1])
                subject = decode_email_header(msg['Subject'])
                sender = decode_email_header(msg['From'])
                date = msg['Date']
                
                checked_count += 1
                log(f"Checking email {checked_count}: {subject[:60]}...")
                
                if is_po_related(subject):
                    body = get_email_body(msg)
                    emails_found.append({
                        "email_id": email_id.decode(),
                        "subject": subject,
                        "sender": sender,
                        "date": date,
                        "body": body[:5000]  # Limit body size
                    })
                    log(f"✓ MATCHED PO email: {subject[:50]}...")
                    
            except Exception as e:
                log(f"Error processing email: {e}", "ERROR")
                continue
        
        mail.logout()
        log(f"Checked {checked_count} emails, found {len(emails_found)} PO-related")
        
    except Exception as e:
        log(f"IMAP error: {e}", "ERROR")
    
    return emails_found

# =========================================
# Ollama Functions
# =========================================

def check_ollama() -> bool:
    try:
        import requests
        r = requests.get("http://localhost:11434/api/tags", timeout=2)
        return r.status_code == 200
    except:
        return False

def extract_po_with_ollama(text: str, context: Dict) -> Dict:
    log("Calling Ollama...")
    try:
        import requests
        prompt = f"""Extract PO info. Return ONLY valid JSON.
Subject: {context.get('subject', '')}
From: {context.get('sender', '')}
Content: {text[:2000]}

Return: {{"customer_name": "name", "customer_email": "email", "po_number": "PO#", "items": [{{"name": "item", "quantity": 1}}]}}"""

        r = requests.post(
            "http://localhost:11434/api/generate",
            json={"model": "llama3.2", "prompt": prompt, "stream": False, "format": "json"},
            timeout=60
        )
        if r.status_code == 200:
            raw = r.json().get("response", "{}")
            raw = re.sub(r'```json\s*', '', raw)
            raw = re.sub(r'```\s*', '', raw)
            return json.loads(raw)
    except Exception as e:
        log(f"Ollama error: {e}", "ERROR")
    return extract_po_basic(text, context)

def extract_po_basic(text: str, context: Dict) -> Dict:
    log("Using basic extraction")
    sender = context.get('sender', '')
    
    if '<' in sender:
        customer_name = sender.split('<')[0].strip().strip('"')
        match = re.search(r'<(.+?)>', sender)
        customer_email = match.group(1) if match else ""
    else:
        customer_name = sender.split('@')[0] if '@' in sender else sender
        customer_email = sender if '@' in sender else ""
    
    po_match = re.search(r'PO[#:\s-]*([A-Z0-9-]+)', context.get('subject', '') + ' ' + text, re.IGNORECASE)
    po_number = po_match.group(0) if po_match else context.get('subject', f"PO-{datetime.now().strftime('%Y%m%d')}")
    
    return {
        "customer_name": customer_name,
        "customer_email": customer_email,
        "po_number": po_number,
        "items": [{"name": "Product", "quantity": 1}],
    }

# =========================================
# Inventory Matching
# =========================================

def match_inventory_items(items: List[Dict]) -> tuple:
    log(f"Matching {len(items)} items...")
    inventory = get_inventory_items()
    available = []
    unavailable = []
    
    for item in items:
        qty = int(item.get('quantity', 1))
        best = None
        for inv in inventory:
            if inv.get('current_stock', 0) >= qty:
                best = inv
                break
        
        if best:
            available.append({
                "name": best.get('item_name', 'Item'),
                "sku": best.get('sku', ''),
                "quantity": qty,
                "unit_price": float(best.get('unit_price', 100) or 100),
            })
        else:
            unavailable.append({"name": item.get('name', ''), "quantity": qty, "reason": "Out of stock"})
    
    return available, unavailable

# =========================================
# Invoice Generator
# =========================================

def generate_invoice(po_data: Dict, items: List[Dict]) -> str:
    """Generate invoice and return the FULL PATH"""
    subtotal = sum(i.get('quantity', 1) * i.get('unit_price', 0) for i in items)
    tax = subtotal * 0.18
    total = subtotal + tax
    
    rows = ""
    for i, item in enumerate(items, 1):
        amt = item.get('quantity', 1) * item.get('unit_price', 0)
        rows += f"<tr><td>{i}</td><td>{item.get('name')}</td><td>{item.get('quantity')}</td><td>₹{item.get('unit_price'):,.2f}</td><td>₹{amt:,.2f}</td></tr>"
    
    html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Invoice - {po_data.get('po_number', 'N/A')}</title>
<style>
body{{font-family:Arial;padding:20px;background:#f5f5f5}}
.invoice{{max-width:800px;margin:auto;background:#fff;box-shadow:0 0 20px rgba(0,0,0,.1)}}
.header{{background:linear-gradient(135deg,#4f46e5,#7c3aed);color:#fff;padding:30px;display:flex;justify-content:space-between}}
.body{{padding:30px}}
table{{width:100%;border-collapse:collapse;margin:20px 0}}
th{{background:#f8f9fa;padding:12px;text-align:left;border-bottom:2px solid #4f46e5}}
td{{padding:12px;border-bottom:1px solid #eee}}
.total-row{{background:#4f46e5;color:#fff;font-weight:bold}}
</style></head>
<body><div class="invoice">
<div class="header">
<div><h1>🏭 MoltBot Industries</h1><p>Mumbai, India | GST: 27AABCU9603R1ZM</p></div>
<div style="text-align:right"><h2>INVOICE</h2><p>#{po_data.get('po_number', 'N/A')}</p></div>
</div>
<div class="body">
<p><strong>Bill To:</strong> {po_data.get('customer_name', 'Customer')}<br>{po_data.get('customer_email', '')}</p>
<p><strong>Date:</strong> {datetime.now().strftime('%B %d, %Y')}</p>
<table>
<tr><th>#</th><th>Item</th><th>Qty</th><th>Price</th><th>Amount</th></tr>
{rows}
<tr><td colspan="4" style="text-align:right"><strong>Subtotal</strong></td><td>₹{subtotal:,.2f}</td></tr>
<tr><td colspan="4" style="text-align:right"><strong>GST (18%)</strong></td><td>₹{tax:,.2f}</td></tr>
<tr class="total-row"><td colspan="4" style="text-align:right"><strong>TOTAL</strong></td><td>₹{total:,.2f}</td></tr>
</table>
<p style="color:#666">Thank you for your business!</p>
</div></div></body></html>"""
    
    filename = f"INV-{datetime.now().strftime('%Y%m%d%H%M%S')}.html"
    filepath = INVOICES_DIR / filename
    filepath.write_text(html, encoding='utf-8')
    
    full_path = str(filepath.absolute())
    log(f"Invoice saved: {full_path}")
    return full_path

# =========================================
# Email Sending - FIXED
# =========================================

def send_email(to: str, subject: str, body: str, attachment_path: Optional[str] = None) -> Dict:
    """Send email with invoice attachment"""
    log(f"=" * 40)
    log(f"SENDING EMAIL")
    log(f"To: {to}")
    log(f"Subject: {subject}")
    log(f"Attachment: {attachment_path}")
    
    if not EMAIL_ADDRESS or not EMAIL_PASSWORD:
        log("Email not configured!", "ERROR")
        return {"success": False, "error": "Configure EMAIL_ADDRESS and EMAIL_PASSWORD in .env"}
    
    try:
        # Create message
        msg = MIMEMultipart('mixed')
        msg['From'] = EMAIL_ADDRESS
        msg['To'] = to
        msg['Subject'] = subject
        
        # Add HTML body
        html_part = MIMEText(body, 'html', 'utf-8')
        msg.attach(html_part)
        
        # Add attachment - FIXED
        if attachment_path:
            attachment_path = str(attachment_path)  # Ensure string
            log(f"Checking attachment path: {attachment_path}")
            
            if os.path.exists(attachment_path):
                log(f"File exists! Size: {os.path.getsize(attachment_path)} bytes")
                
                with open(attachment_path, 'rb') as f:
                    file_data = f.read()
                
                # Create attachment
                part = MIMEBase('application', 'octet-stream')
                part.set_payload(file_data)
                encoders.encode_base64(part)
                
                filename = os.path.basename(attachment_path)
                part.add_header('Content-Disposition', f'attachment; filename="{filename}"')
                msg.attach(part)
                
                log(f"✓ Attached: {filename}")
            else:
                log(f"✗ File NOT found: {attachment_path}", "ERROR")
        else:
            log("No attachment path provided", "WARNING")
        
        # Send email
        log(f"Connecting to {SMTP_SERVER}:{SMTP_PORT}...")
        
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        log(f"✓ EMAIL SENT SUCCESSFULLY!")
        log(f"=" * 40)
        return {"success": True, "message": f"Sent to {to}"}
        
    except smtplib.SMTPAuthenticationError as e:
        log(f"SMTP Auth Error: {e}", "ERROR")
        return {"success": False, "error": "Authentication failed - check App Password"}
    except Exception as e:
        log(f"Email error: {e}", "ERROR")
        return {"success": False, "error": str(e)}

# =========================================
# FastAPI App
# =========================================

app = FastAPI(title="PO Processor API v3.2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    return {"message": "PO Processor API v3.2", "status": "running"}

@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "components": {
            "ollama": check_ollama(),
            "email": bool(EMAIL_ADDRESS and EMAIL_PASSWORD),
            "inventory": {"total_items": get_inventory_summary()["total_items"]}
        }
    }

@app.get("/debug-log")
async def debug_log():
    if LOG_FILE.exists():
        return {"logs": LOG_FILE.read_text().split('\n')[-50:]}
    return {"logs": []}

@app.post("/process-complete")
async def process_complete(
    email_subject: str = Form(...),
    email_sender: str = Form(...),
    email_body: str = Form(...),
    email_date: Optional[str] = Form(None),
    auto_reply: str = Form("false")  # Changed to string
):
    """Complete pipeline with auto-reply"""
    
    # Convert auto_reply string to boolean
    should_send_reply = auto_reply.lower() in ('true', '1', 'yes', 'on')
    
    log("=" * 50)
    log(f"PROCESS COMPLETE START")
    log(f"Subject: {email_subject}")
    log(f"Sender: {email_sender}")
    log(f"Auto-reply: {should_send_reply}")
    
    try:
        # 1. Extract PO
        context = {"sender": email_sender, "subject": email_subject}
        po_data = extract_po_with_ollama(email_body, context) if check_ollama() else extract_po_basic(email_body, context)
        log(f"PO: {po_data.get('po_number')}, Customer: {po_data.get('customer_name')}")
        
        # 2. Check inventory
        items = po_data.get('items', [{"name": "Product", "quantity": 1}])
        available, unavailable = match_inventory_items(items)
        log(f"Available: {len(available)}, Unavailable: {len(unavailable)}")
        
        # 3. Generate invoice
        invoice_path = None
        invoice_name = None
        if available:
            invoice_path = generate_invoice(po_data, available)
            invoice_name = os.path.basename(invoice_path)
            log(f"Invoice path: {invoice_path}")
        
        # 4. Send reply if auto_reply is enabled
        email_result = {"sent": False, "to": None, "error": None}
        
        if should_send_reply and invoice_path:
            # Get recipient email
            recipient = po_data.get('customer_email', '')
            if not recipient:
                match = re.search(r'[\w.-]+@[\w.-]+\.\w+', email_sender)
                recipient = match.group(0) if match else ""
            
            log(f"Recipient: {recipient}")
            
            if recipient:
                # Create email body
                email_body_html = f"""
                <html>
                <body style="font-family: Arial, sans-serif; line-height: 1.6;">
                    <p>Dear {po_data.get('customer_name', 'Customer')},</p>
                    
                    <p>Thank you for your Purchase Order <strong>{po_data.get('po_number', 'N/A')}</strong>.</p>
                    
                    <p>Please find the invoice attached to this email.</p>
                    
                    <p>Best regards,<br>
                    <strong>MoltBot Industries</strong><br>
                    Sales Team</p>
                </body>
                </html>
                """
                
                result = send_email(
                    to=recipient,
                    subject=f"Re: {email_subject} - Invoice for {po_data.get('po_number', 'your order')}",
                    body=email_body_html,
                    attachment_path=invoice_path  # Pass full path
                )
                
                email_result = {
                    "sent": result.get("success", False),
                    "to": recipient,
                    "error": result.get("error")
                }
            else:
                email_result["error"] = "No recipient email found"
        
        # 5. Save order to database
        order_id = None
        if available:
            order_id = save_order(po_data, available, invoice_path or '', email_result.get('sent', False))
        
        log(f"PROCESS COMPLETE END")
        log("=" * 50)
        
        return {
            "success": True,
            "order_id": order_id,
            "po_data": po_data,
            "inventory": {"available": available, "unavailable": unavailable},
            "invoice": {
                "generated": invoice_path is not None,
                "name": invoice_name,
                "path": invoice_path,
                "download_url": f"/download-invoice/{invoice_name}" if invoice_name else None
            },
            "email": email_result
        }
    except Exception as e:
        log(f"Error: {e}", "ERROR")
        raise HTTPException(500, str(e))

class SendReplyRequest(BaseModel):
    to_email: str
    subject: str
    body: str
    invoice_path: Optional[str] = None

@app.post("/send-reply")
async def send_reply_endpoint(request: SendReplyRequest):
    """Manual send reply endpoint"""
    invoice_path = request.invoice_path
    
    # If invoice_path is just a filename, resolve to full path
    if invoice_path and not os.path.isabs(invoice_path):
        # Check if it's in the invoices directory
        full_path = INVOICES_DIR / invoice_path
        if full_path.exists():
            invoice_path = str(full_path)
            log(f"Resolved invoice path: {invoice_path}")
        else:
            log(f"Invoice not found at: {full_path}", "WARNING")
    
    return send_email(request.to_email, request.subject, request.body, invoice_path)

@app.get("/download-invoice/{name}")
async def download_invoice(name: str):
    path = INVOICES_DIR / name
    if not path.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(str(path), media_type="text/html", filename=name)

# =========================================
# Admin Dashboard Endpoints
# =========================================

@app.get("/api/orders")
async def get_orders(limit: int = 50):
    """Get all processed orders"""
    return {"orders": get_all_orders(limit)}

@app.get("/api/stats")
async def get_stats():
    """Get dashboard statistics"""
    return get_order_stats()

@app.post("/scan-inbox")
async def scan_inbox(limit: int = 20, auto_process: bool = False, auto_reply: bool = True):
    """Scan inbox for PO-related emails, process them, and optionally send invoice replies"""
    log(f"Scan inbox requested: limit={limit}, auto_process={auto_process}, auto_reply={auto_reply}")
    
    emails = scan_inbox_for_pos(limit)
    
    if not emails:
        return {"success": True, "message": "No PO emails found", "emails_found": 0, "processed": []}
    
    processed = []
    if auto_process:
        for email_data in emails:
            try:
                context = {"sender": email_data['sender'], "subject": email_data['subject']}
                po_data = extract_po_with_ollama(email_data['body'], context) if check_ollama() else extract_po_basic(email_data['body'], context)
                
                items = po_data.get('items', [{"name": "Product", "quantity": 1}])
                available, unavailable = match_inventory_items(items)
                
                invoice_path = None
                email_sent = False
                
                if available:
                    invoice_path = generate_invoice(po_data, available)
                    
                    # Auto-send reply with invoice if enabled
                    if auto_reply and invoice_path:
                        # Get recipient email - ALWAYS extract from sender field first (most reliable)
                        recipient = ""
                        
                        # Extract email from sender field (e.g., "Name <email@domain.com>")
                        sender_match = re.search(r'[\w.-]+@[\w.-]+\.\w+', email_data['sender'])
                        if sender_match:
                            recipient = sender_match.group(0)
                        
                        # Validate: if po_data has a valid email, use that instead
                        po_email = po_data.get('customer_email', '')
                        if po_email and '@' in po_email and '.' in po_email.split('@')[-1]:
                            # Looks like a valid email
                            recipient = po_email
                        
                        log(f"Recipient extracted: {recipient}")
                        if recipient:
                            log(f"Auto-replying to: {recipient}")
                            email_body_html = f"""
                            <html>
                            <body style="font-family: Arial, sans-serif; line-height: 1.6;">
                                <p>Dear {po_data.get('customer_name', 'Customer')},</p>
                                
                                <p>Thank you for your Purchase Order <strong>{po_data.get('po_number', 'N/A')}</strong>.</p>
                                
                                <p>Please find the invoice attached to this email.</p>
                                
                                <p>Best regards,<br>
                                <strong>MoltBot Industries</strong><br>
                                Sales Team</p>
                            </body>
                            </html>
                            """
                            
                            result = send_email(
                                to=recipient,
                                subject=f"Re: {email_data['subject']} - Invoice for {po_data.get('po_number', 'your order')}",
                                body=email_body_html,
                                attachment_path=invoice_path
                            )
                            email_sent = result.get("success", False)
                            if email_sent:
                                log(f"✓ Reply sent to {recipient}")
                            else:
                                log(f"✗ Failed to send reply: {result.get('error')}", "ERROR")
                    
                    save_order(po_data, available, invoice_path, email_sent)
                
                processed.append({
                    "subject": email_data['subject'],
                    "po_number": po_data.get('po_number'),
                    "customer": po_data.get('customer_name'),
                    "customer_email": recipient if 'recipient' in locals() else po_data.get('customer_email'),
                    "items_available": len(available),
                    "invoice_generated": invoice_path is not None,
                    "invoice_name": os.path.basename(invoice_path) if invoice_path else None,
                    "email_sent": email_sent
                })
            except Exception as e:
                log(f"Error processing email: {e}", "ERROR")
                processed.append({"subject": email_data['subject'], "error": str(e)})
    
    return {
        "success": True,
        "emails_found": len(emails),
        "emails": emails if not auto_process else None,
        "processed": processed if auto_process else None
    }

@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard():
    """Serve admin dashboard"""
    dashboard_path = STATIC_DIR / "admin_dashboard.html"
    if dashboard_path.exists():
        return HTMLResponse(content=dashboard_path.read_text(encoding='utf-8'))
    return HTMLResponse(content="<h1>Admin Dashboard Not Found</h1><p>Please create static/admin_dashboard.html</p>")

if __name__ == "__main__":
    init_orders_db()  # Initialize orders database
    print("\n" + "=" * 50)
    print("🚀 PO Processor API v3.2")
    print("=" * 50)
    print(f"📍 http://127.0.0.1:8001")
    print(f"📚 http://127.0.0.1:8001/docs")
    print(f"📋 http://127.0.0.1:8001/debug-log")
    print(f"🖥️  http://127.0.0.1:8001/admin")
    print(f"🔌 Ollama: {'✅' if check_ollama() else '❌'}")
    print(f"📧 Email: {'✅ ' + EMAIL_ADDRESS if EMAIL_ADDRESS else '❌ Not configured'}")
    print(f"📦 Inventory: {get_inventory_summary()['total_items']} items")
    print("=" * 50 + "\n")
    
    uvicorn.run(app, host="127.0.0.1", port=8001)