"""
Main PO Processing Pipeline - COMPLETE
Integrates: Email Reader -> OCR -> LLM Extraction -> Inventory Check -> Invoice -> Email Reply
"""

import os
import sys
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agents.gmail_agent import EmailReader, EmailSender
from agents.ocr_agent import OCRAgent
from agents.llm_client import OllamaClient
from agents.inventory_manager import InventoryManager
from agents.invoice_generator import InvoiceGenerator


class POProcessor:
    """
    Complete PO Processing Pipeline
    
    Flow:
    1. Fetch PO-related emails
    2. Extract text from attachments (PDF, DOCX, images)
    3. Combine email body + attachment text
    4. Send to LLM for structured extraction
    5. Check inventory for each item
    6. Generate invoice for available items
    7. Send reply email with invoice
    8. Return structured PO data
    """
    
    def __init__(self):
        self.email_reader = EmailReader()
        self.email_sender = EmailSender()
        self.ocr_agent = OCRAgent()
        self.llm_client = OllamaClient()
        self.inventory_manager = InventoryManager()
        self.invoice_generator = InvoiceGenerator()
        
    def check_system(self) -> Dict[str, bool]:
        """Check if all components are ready"""
        status = {
            "email_configured": bool(
                os.getenv("EMAIL_ADDRESS") and os.getenv("EMAIL_PASSWORD")
            ),
            "ollama_running": self.llm_client.is_available(),
            "ocr_available": any(self.ocr_agent.get_status().values()),
        }
        
        print("\n[System Check]")
        print(f"   {'[OK]' if status['email_configured'] else '[X]'} Email credentials configured")
        print(f"   {'[OK]' if status['ollama_running'] else '[X]'} Ollama server running")
        print(f"   {'[OK]' if status['ocr_available'] else '[X]'} OCR capabilities available")
        
        # Show OCR details
        ocr_status = self.ocr_agent.get_status()
        print("\n   OCR Methods:")
        for method, available in ocr_status.items():
            print(f"      {'[OK]' if available else '[X]'} {method}")
        
        # Inventory check
        inv_summary = self.inventory_manager.get_inventory_summary()
        print(f"\n   Inventory: {inv_summary['total_items']} items, {inv_summary['low_stock_items']} low stock")
        
        return status
    
    def _extract_sender_email(self, sender: str) -> str:
        """Extract email address from sender string like 'Name <email@example.com>'"""
        match = re.search(r'<(.+?)>', sender)
        if match:
            return match.group(1)
        # If no angle brackets, assume the whole string is an email
        if '@' in sender:
            return sender.strip()
        return ""
    
    def process_email(self, email_data: Dict[str, Any], send_reply: bool = False) -> Dict[str, Any]:
        """
        Process a single email with attachments
        
        Args:
            email_data: Email dict from gmail_agent
            send_reply: Whether to send reply email with invoice
            
        Returns:
            Dict with extracted PO data and processing results
        """
        
        print(f"\n{'='*60}")
        print(f"Processing: {email_data.get('subject', 'No Subject')}")
        print(f"From: {email_data.get('sender', 'Unknown')}")
        print(f"{'='*60}")
        
        # Step 1: Get email body text
        body_text = email_data.get('body_text', '')
        print(f"\n[1] Email body: {len(body_text)} characters")
        
        # Step 2: Extract text from attachments
        attachment_texts = []
        attachments = email_data.get('attachments', [])
        
        if attachments:
            print(f"[2] Processing {len(attachments)} attachment(s)...")
            
            for att in attachments:
                filepath = att.get('saved_path')
                filename = att.get('filename', 'unknown')
                
                if filepath and os.path.exists(filepath):
                    print(f"    Extracting: {filename}")
                    result = self.ocr_agent.extract(filepath)
                    
                    if result.success:
                        print(f"    -> Extracted {len(result.text)} chars ({result.extraction_method})")
                        attachment_texts.append({
                            'filename': filename,
                            'text': result.text,
                            'method': result.extraction_method
                        })
                    else:
                        print(f"    -> Failed: {result.error}")
                else:
                    print(f"    -> File not found: {filepath}")
        else:
            print("[2] No attachments")
        
        # Step 3: Combine all text
        combined_text = body_text + "\n\n"
        for att_text in attachment_texts:
            combined_text += f"\n=== ATTACHMENT: {att_text['filename']} ===\n"
            combined_text += att_text['text']
            combined_text += "\n=== END ATTACHMENT ===\n"
        
        print(f"[3] Total text for LLM: {len(combined_text)} characters")
        
        # Step 4: Extract structured PO data using LLM
        print("[4] Sending to LLM for extraction...")
        
        po_data = self.llm_client.extract_po_data(
            raw_text=combined_text,
            email_context={
                'sender': email_data.get('sender', ''),
                'subject': email_data.get('subject', ''),
                'date': email_data.get('date', '')
            }
        )
        
        po_dict = {
            'customer_name': po_data.customer_name,
            'customer_gstin': po_data.customer_gstin,
            'customer_pan': po_data.customer_pan,
            'contact_person': po_data.contact_person,
            'customer_email': po_data.customer_email,
            'customer_phone': po_data.customer_phone,
            'billing_address': po_data.billing_address,
            'shipping_address': po_data.shipping_address,
            'po_number': po_data.po_number,
            'po_date': po_data.po_date,
            'delivery_date': po_data.delivery_date,
            'items': po_data.items,
            'subtotal': po_data.subtotal,
            'tax_amount': po_data.tax_amount,
            'grand_total': po_data.grand_total,
            'payment_terms': po_data.payment_terms,
            'notes': po_data.notes,
        }
        
        print(f"\n    Customer: {po_data.customer_name or 'Not found'}")
        print(f"    GSTIN: {po_data.customer_gstin or 'Not found'}")
        print(f"    PO Number: {po_data.po_number or 'Not found'}")
        print(f"    Items: {len(po_data.items)}")
        print(f"    Confidence: {po_data.extraction_confidence * 100:.0f}%")
        
        # Step 5: Check inventory for each item
        print("\n[5] Checking inventory...")
        inventory_results = self.inventory_manager.check_availability(po_data.items)
        
        available_items = []
        unavailable_items = []
        
        for inv_result in inventory_results:
            if inv_result.is_available and inv_result.matched_item:
                available_items.append({
                    'name': inv_result.matched_item,
                    'quantity': min(inv_result.requested_qty, inv_result.available_qty),
                    'unit': 'pcs',
                    'unit_price': inv_result.unit_price,
                    'sku': inv_result.matched_sku,
                    'original_request': inv_result.requested_item
                })
                print(f"    [OK] {inv_result.requested_item} -> {inv_result.matched_item} ({inv_result.status})")
            else:
                unavailable_items.append({
                    'name': inv_result.requested_item,
                    'quantity': inv_result.requested_qty,
                    'reason': inv_result.status
                })
                print(f"    [X] {inv_result.requested_item} ({inv_result.status})")
        
        print(f"\n    Available: {len(available_items)}, Unavailable: {len(unavailable_items)}")
        
        # Step 6: Generate invoice for available items
        invoice_path = None
        if available_items:
            print("\n[6] Generating invoice...")
            invoice_path = self.invoice_generator.create_invoice(po_dict, available_items)
            print(f"    Invoice saved: {invoice_path}")
        else:
            print("\n[6] No available items - skipping invoice generation")
        
        # Step 7: Send reply email (if enabled)
        email_sent = False
        if send_reply and invoice_path:
            print("\n[7] Sending reply email...")
            
            # Get recipient email
            recipient = po_data.customer_email or self._extract_sender_email(email_data.get('sender', ''))
            
            if recipient:
                # Generate email body using LLM
                email_body = self.llm_client.generate_response_email(
                    po_data,
                    [{'name': i['name'], 'available': True, 'qty_available': i['quantity']} for i in available_items] +
                    [{'name': i['name'], 'available': False, 'qty_available': 0} for i in unavailable_items]
                )
                
                send_result = self.email_sender.send_reply(
                    to_email=recipient,
                    subject=f"Re: {email_data.get('subject', 'Your Purchase Order')}",
                    body=email_body,
                    attachment_path=invoice_path,
                    original_message_id=email_data.get('message_id')
                )
                
                if send_result['success']:
                    print(f"    Email sent to: {recipient}")
                    email_sent = True
                else:
                    print(f"    Failed to send: {send_result.get('error')}")
            else:
                print("    No recipient email found - skipping")
        
        # Build result
        result = {
            'email_id': email_data.get('email_id'),
            'message_id': email_data.get('message_id'),
            'subject': email_data.get('subject'),
            'sender': email_data.get('sender'),
            'date': email_data.get('date'),
            'attachments_processed': len(attachment_texts),
            'po_data': po_dict,
            'extraction_confidence': po_data.extraction_confidence,
            'extraction_model': po_data.extraction_model,
            'inventory_check': {
                'available_items': available_items,
                'unavailable_items': unavailable_items
            },
            'invoice_path': invoice_path,
            'email_sent': email_sent
        }
        
        return result
    
    def process_new_emails(self, limit: int = 10, send_replies: bool = False) -> List[Dict[str, Any]]:
        """
        Fetch and process new PO-related emails
        
        Args:
            limit: Maximum emails to process
            send_replies: Whether to send reply emails with invoices
            
        Returns:
            List of processed PO data
        """
        
        print("\n" + "=" * 60)
        print("PO Email Processing Pipeline")
        print("=" * 60)
        
        # Check system
        status = self.check_system()
        
        if not status['email_configured']:
            print("\n[ERROR] Email not configured. Set EMAIL_ADDRESS and EMAIL_PASSWORD in .env")
            return []
        
        if not status['ollama_running']:
            print("\n[ERROR] Ollama not running. Start with: ollama serve")
            return []
        
        # Connect to email
        print("\n[Connecting to email...]")
        try:
            self.email_reader.connect()
            print("   Connected successfully")
        except Exception as e:
            print(f"   Connection failed: {e}")
            return []
        
        # Fetch PO emails
        print(f"\n[Fetching PO-related emails (limit: {limit})...]")
        po_emails = self.email_reader.fetch_emails(
            unread_only=False,  # Set to True in production
            po_only=True,
            limit=limit
        )
        
        print(f"   Found {len(po_emails)} PO-related emails")
        
        # Process each email
        results = []
        for email_data in po_emails:
            if 'error' in email_data:
                print(f"\n[SKIP] Email {email_data.get('email_id')}: {email_data['error']}")
                continue
            
            result = self.process_email(email_data, send_reply=send_replies)
            results.append(result)
        
        # Disconnect
        self.email_reader.disconnect()
        
        # Summary
        print("\n" + "=" * 60)
        print("Processing Summary")
        print("=" * 60)
        print(f"   Total emails processed: {len(results)}")
        
        successful = [r for r in results if r['extraction_confidence'] > 0.5]
        print(f"   Successful extractions: {len(successful)}")
        
        invoices_generated = [r for r in results if r.get('invoice_path')]
        print(f"   Invoices generated: {len(invoices_generated)}")
        
        emails_sent = [r for r in results if r.get('email_sent')]
        print(f"   Emails sent: {len(emails_sent)}")
        
        if successful:
            print("\n   Extracted POs:")
            for r in successful:
                print(f"      - {r['po_data']['po_number'] or 'Unknown PO'} from {r['po_data']['customer_name'] or 'Unknown'}")
        
        return results


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description='PO Processing Pipeline')
    parser.add_argument('--send-replies', action='store_true', help='Send reply emails with invoices')
    parser.add_argument('--limit', type=int, default=5, help='Maximum emails to process')
    args = parser.parse_args()
    
    processor = POProcessor()
    results = processor.process_new_emails(limit=args.limit, send_replies=args.send_replies)
    
    # Save results to JSON for later use
    if results:
        import json
        output_file = "data/extracted_pos.json"
        os.makedirs("data", exist_ok=True)
        
        with open(output_file, 'w') as f:
            json.dump(results, f, indent=2, default=str)
        
        print(f"\nResults saved to: {output_file}")


if __name__ == "__main__":
    main()
