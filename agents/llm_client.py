"""
LLM Client for Ollama Integration
Extracts structured PO data from raw text using local LLMs
"""

import os
import json
import re
import requests
from typing import Dict, Any, List, Optional, Union
from dataclasses import dataclass, asdict
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()


@dataclass
class LineItem:
    """Represents a single item in a Purchase Order"""
    name: str
    quantity: float
    unit: str = "pcs"
    unit_price: float = 0.0
    total_price: float = 0.0
    sku: str = ""
    description: str = ""


@dataclass
class POData:
    """Structured Purchase Order data with full billing details"""
    # Company/Customer Details
    customer_name: str  # Company or person name
    customer_gstin: str  # GST Number
    customer_pan: str  # PAN if available
    contact_person: str  # Contact person name
    customer_email: str
    customer_phone: str
    billing_address: str  # Full billing address
    shipping_address: str  # Shipping address if different
    # PO Details
    po_number: str
    po_date: str
    delivery_date: str
    # Line Items
    items: List[Dict[str, Any]]
    # Totals
    subtotal: float
    tax_amount: float
    grand_total: float
    # Other
    payment_terms: str
    notes: str
    raw_text: str = ""
    extraction_confidence: float = 0.0
    extraction_model: str = ""


class OllamaClient:
    """
    Client for interacting with local Ollama instance
    
    Features:
    - Structured PO data extraction
    - JSON validation and repair
    - Retry logic with fallback
    - Multiple model support
    """
    
    def __init__(
        self,
        base_url: str = None,
        model: str = None,
        timeout: int = 120
    ):
        self.base_url = base_url or os.getenv("OLLAMA_URL", "http://localhost:11434")
        self.model = model or os.getenv("OLLAMA_MODEL", "llama3.2")
        self.timeout = timeout
        self.fallback_models = ["llama3.2", "mistral", "phi3", "gemma2"]
        
    def is_available(self) -> bool:
        """Check if Ollama server is running"""
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=5)
            return response.status_code == 200
        except requests.exceptions.RequestException:
            return False
    
    def list_models(self) -> List[str]:
        """Get list of available models"""
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=10)
            if response.status_code == 200:
                data = response.json()
                return [model["name"] for model in data.get("models", [])]
        except Exception:
            pass
        return []
    
    def _generate(
        self,
        prompt: str,
        model: str = None,
        system_prompt: str = None,
        temperature: float = 0.1,
        format_json: bool = True
    ) -> Optional[str]:
        """Raw generation call to Ollama"""
        payload = {
            "model": model or self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": 2048,
            }
        }
        
        if system_prompt:
            payload["system"] = system_prompt
        
        if format_json:
            payload["format"] = "json"
        
        try:
            response = requests.post(
                f"{self.base_url}/api/generate",
                json=payload,
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                result = response.json()
                return result.get("response", "")
            else:
                print(f"Ollama error: {response.status_code} - {response.text}")
                return None
                
        except requests.exceptions.Timeout:
            print(f"Ollama request timed out after {self.timeout}s")
            return None
        except requests.exceptions.RequestException as e:
            print(f"Ollama connection error: {e}")
            return None
    
    def _clean_json_response(self, response: str) -> str:
        """Clean and repair malformed JSON from LLM"""
        if not response:
            return "{}"
        
        # Remove markdown code blocks
        response = re.sub(r'```json\s*', '', response)
        response = re.sub(r'```\s*', '', response)
        
        # Find JSON object boundaries
        start = response.find('{')
        end = response.rfind('}')
        
        if start != -1 and end != -1 and end > start:
            response = response[start:end + 1]
        
        # Fix common LLM JSON errors
        response = response.replace("'", '"')  # Single to double quotes
        response = re.sub(r',\s*}', '}', response)  # Remove trailing commas
        response = re.sub(r',\s*]', ']', response)  # Remove trailing commas in arrays
        
        return response.strip()
    
    def _parse_json_safe(self, response: str) -> Dict[str, Any]:
        """Safely parse JSON with error handling"""
        cleaned = self._clean_json_response(response)
        
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError as e:
            print(f"JSON parse error: {e}")
            print(f"Raw response: {cleaned[:500]}...")
            return {}
    
    def extract_po_data(
        self,
        raw_text: str,
        email_context: Dict[str, str] = None
    ) -> POData:
        """
        Extract structured PO data from raw text
        
        Args:
            raw_text: The raw text from email body or OCR
            email_context: Optional dict with sender, subject, date
            
        Returns:
            POData object with extracted information
        """
        
        # Build context from email if available
        context_str = ""
        if email_context:
            context_str = f"""
Email Context:
- From: {email_context.get('sender', 'Unknown')}
- Subject: {email_context.get('subject', 'Unknown')}
- Date: {email_context.get('date', 'Unknown')}
"""
        
        system_prompt = """You are a precise data extraction assistant. 
Your job is to extract Purchase Order information from text and return ONLY valid JSON.
Be thorough but accurate - only extract information that is clearly present.
If a field is not found, use empty string "" for text or 0 for numbers."""

        extraction_prompt = f"""Extract Purchase Order details from the following text and return a JSON object.

{context_str}

=== RAW TEXT START ===
{raw_text[:4000]}
=== RAW TEXT END ===

Return ONLY a JSON object with this exact structure:
{{
    "customer_name": "Company or firm name",
    "customer_gstin": "15-digit GST number if found",
    "customer_pan": "10-character PAN if found",
    "contact_person": "Contact person name",
    "customer_email": "Email address",
    "customer_phone": "Phone number with country code",
    "billing_address": "Full billing address with city, state, pincode",
    "shipping_address": "Shipping address if different from billing",
    "po_number": "PO number, order number, or reference",
    "po_date": "Date in YYYY-MM-DD format",
    "delivery_date": "Required delivery date in YYYY-MM-DD format",
    "items": [
        {{
            "name": "Item name or description",
            "quantity": 1,
            "unit": "pcs/kg/box/nos/etc",
            "unit_price": 0.00,
            "sku": "SKU or product code",
            "hsn_code": "HSN/SAC code if available",
            "description": "Additional details"
        }}
    ],
    "subtotal": 0.00,
    "tax_amount": 0.00,
    "grand_total": 0.00,
    "payment_terms": "Payment terms like Net 30, COD, etc",
    "notes": "Special instructions or notes"
}}

Extract ALL items mentioned. If prices are not specified, use 0.
Return ONLY the JSON object, no explanation."""

        # Try primary model
        response = self._generate(
            prompt=extraction_prompt,
            system_prompt=system_prompt,
            temperature=0.1,
            format_json=True
        )
        
        # Try fallback models if primary fails
        if not response:
            available_models = self.list_models()
            for fallback in self.fallback_models:
                if fallback in available_models and fallback != self.model:
                    print(f"Trying fallback model: {fallback}")
                    response = self._generate(
                        prompt=extraction_prompt,
                        model=fallback,
                        system_prompt=system_prompt,
                        temperature=0.1,
                        format_json=True
                    )
                    if response:
                        break
        
        # Parse response
        data = self._parse_json_safe(response) if response else {}
        
        # Calculate confidence based on extracted fields
        confidence = self._calculate_confidence(data)
        
        # Build POData object
        return POData(
            customer_name=data.get("customer_name", ""),
            customer_gstin=data.get("customer_gstin", ""),
            customer_pan=data.get("customer_pan", ""),
            contact_person=data.get("contact_person", ""),
            customer_email=data.get("customer_email", ""),
            customer_phone=data.get("customer_phone", ""),
            billing_address=data.get("billing_address", ""),
            shipping_address=data.get("shipping_address", ""),
            po_number=data.get("po_number", ""),
            po_date=data.get("po_date", ""),
            delivery_date=data.get("delivery_date", ""),
            items=data.get("items", []),
            subtotal=float(data.get("subtotal", 0)),
            tax_amount=float(data.get("tax_amount", 0)),
            grand_total=float(data.get("grand_total", 0)),
            payment_terms=data.get("payment_terms", ""),
            notes=data.get("notes", ""),
            raw_text=raw_text[:1000],
            extraction_confidence=confidence,
            extraction_model=self.model
        )
    
    def _calculate_confidence(self, data: Dict[str, Any]) -> float:
        """Calculate extraction confidence score"""
        if not data:
            return 0.0
        
        score = 0.0
        weights = {
            "customer_name": 0.15,
            "po_number": 0.20,
            "items": 0.30,
            "customer_email": 0.10,
            "po_date": 0.10,
            "grand_total": 0.15,
        }
        
        for field, weight in weights.items():
            value = data.get(field)
            if field == "items":
                if value and len(value) > 0:
                    # Check if items have meaningful data
                    valid_items = [
                        item for item in value 
                        if item.get("name") and item.get("quantity", 0) > 0
                    ]
                    if valid_items:
                        score += weight * (len(valid_items) / len(value))
            elif value and str(value).strip():
                score += weight
        
        return round(min(score, 1.0), 2)
    
    def classify_email(
        self,
        subject: str,
        body: str,
        sender: str
    ) -> Dict[str, Any]:
        """
        Classify if an email is PO-related using LLM
        
        Returns:
            Dict with is_po, confidence, category, reason
        """
        
        prompt = f"""Analyze this email and determine if it's related to a Purchase Order (PO).

Subject: {subject}
From: {sender}
Body (first 1000 chars):
{body[:1000]}

Return a JSON object:
{{
    "is_po": true or false,
    "confidence": 0.0 to 1.0,
    "category": "purchase_order" | "quotation_request" | "invoice" | "general_inquiry" | "spam" | "other",
    "reason": "Brief explanation",
    "urgency": "high" | "medium" | "low"
}}"""

        response = self._generate(
            prompt=prompt,
            temperature=0.1,
            format_json=True
        )
        
        if response:
            return self._parse_json_safe(response)
        
        return {
            "is_po": False,
            "confidence": 0.0,
            "category": "unknown",
            "reason": "LLM classification failed",
            "urgency": "low"
        }
    
    def generate_response_email(
        self,
        po_data: POData,
        inventory_status: List[Dict[str, Any]],
        template: str = "professional"
    ) -> str:
        """
        Generate a professional response email
        
        Args:
            po_data: Extracted PO information
            inventory_status: List of items with availability status
            template: Email tone (professional, friendly, formal)
        """
        
        # Build inventory summary
        available = [i for i in inventory_status if i.get("available", False)]
        unavailable = [i for i in inventory_status if not i.get("available", False)]
        
        inventory_summary = f"""
Available Items ({len(available)}):
{chr(10).join([f"- {i['name']}: {i['qty_available']} available" for i in available]) or "None"}

Out of Stock Items ({len(unavailable)}):
{chr(10).join([f"- {i['name']}: Currently unavailable" for i in unavailable]) or "None"}
"""

        prompt = f"""Write a {template} business email response for a Purchase Order.

Customer: {po_data.customer_name}
PO Number: {po_data.po_number}

{inventory_summary}

The email should:
1. Thank them for their order
2. Confirm which items are available and will be processed
3. Politely inform about out-of-stock items with expected restock if known
4. Mention that an invoice is attached (for available items)
5. Provide contact information for questions

Keep it concise and professional. Return ONLY the email body text, no JSON."""

        response = self._generate(
            prompt=prompt,
            temperature=0.3,
            format_json=False
        )
        
        return response or self._default_response_email(po_data, available, unavailable)
    
    def _default_response_email(
        self,
        po_data: POData,
        available: List,
        unavailable: List
    ) -> str:
        """Fallback email template if LLM fails"""
        
        return f"""Dear {po_data.customer_name or 'Valued Customer'},

Thank you for your Purchase Order {po_data.po_number or '(Reference Pending)'}.

We have processed your request and are pleased to confirm the following:

✓ Items Available for Immediate Processing: {len(available)}
✗ Items Currently Out of Stock: {len(unavailable)}

{f"Please note that the following items are temporarily unavailable: {', '.join([i['name'] for i in unavailable])}. We will notify you once they are back in stock." if unavailable else "All requested items are available and will be processed."}

Please find the invoice for available items attached to this email.

If you have any questions, please don't hesitate to contact us.

Best regards,
Sales Team"""

    def summarize_po(self, po_data: POData) -> str:
        """Generate a brief summary of the PO for logging/display"""
        
        prompt = f"""Summarize this Purchase Order in 2-3 sentences:

Customer: {po_data.customer_name}
PO Number: {po_data.po_number}
Date: {po_data.po_date}
Items: {len(po_data.items)} items
Total: {po_data.grand_total}

Return only the summary text, no JSON."""

        response = self._generate(
            prompt=prompt,
            temperature=0.3,
            format_json=False
        )
        
        if response:
            return response.strip()
        
        return f"PO #{po_data.po_number} from {po_data.customer_name} - {len(po_data.items)} items, Total: ₹{po_data.grand_total}"


def get_llm_client() -> OllamaClient:
    """Factory function to get configured LLM client"""
    return OllamaClient()


# ============================================================
# TESTING
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("LLM Client Test - Ollama Integration")
    print("=" * 60)
    
    client = OllamaClient()
    
    # Test 1: Check Ollama availability
    print("\n[Test 1] Checking Ollama server...")
    if client.is_available():
        print("✅ Ollama is running")
        models = client.list_models()
        print(f"   Available models: {', '.join(models) if models else 'None found'}")
    else:
        print("❌ Ollama is not running!")
        print("   Start it with: ollama serve")
        print("   Then pull a model: ollama pull llama3.2")
        exit(1)
    
    # Test 2: PO Data Extraction
    print("\n[Test 2] Testing PO data extraction...")
    
    sample_po_text = """
    PURCHASE ORDER
    
    From: ABC Manufacturing Ltd.
    Contact: John Smith
    Email: john.smith@abcmfg.com
    Phone: +91 98765 43210
    Address: 123 Industrial Area, Mumbai 400001
    
    PO Number: PO-2025-001234
    Date: 28-Jan-2025
    Delivery Required By: 05-Feb-2025
    
    Items:
    1. Steel Bolts M10x50mm - Qty: 500 pcs @ ₹12.50 each = ₹6,250
    2. Hex Nuts M10 - Qty: 500 pcs @ ₹5.00 each = ₹2,500
    3. Spring Washers M10 - Qty: 1000 pcs @ ₹2.00 each = ₹2,000
    4. Bearing SKF 6205 - Qty: 20 pcs @ ₹450.00 each = ₹9,000
    
    Subtotal: ₹19,750
    GST (18%): ₹3,555
    Grand Total: ₹23,305
    
    Payment Terms: Net 30
    
    Notes: Please ensure proper packaging. Delivery at back gate only.
    """
    
    print("   Extracting data from sample PO...")
    po_data = client.extract_po_data(
        raw_text=sample_po_text,
        email_context={
            "sender": "john.smith@abcmfg.com",
            "subject": "PO-2025-001234 - Urgent Order",
            "date": "2025-01-28"
        }
    )
    
    print(f"\n   📋 Extraction Results:")
    print(f"   Customer: {po_data.customer_name}")
    print(f"   Email: {po_data.customer_email}")
    print(f"   PO Number: {po_data.po_number}")
    print(f"   PO Date: {po_data.po_date}")
    print(f"   Items: {len(po_data.items)}")
    for i, item in enumerate(po_data.items, 1):
        print(f"      {i}. {item.get('name', 'Unknown')} - Qty: {item.get('quantity', 0)}")
    print(f"   Grand Total: ₹{po_data.grand_total}")
    print(f"   Confidence: {po_data.extraction_confidence * 100}%")
    
    # Test 3: Email Classification
    print("\n[Test 3] Testing email classification...")
    
    classification = client.classify_email(
        subject="Request for PO",
        body="Please find attached our purchase order for industrial supplies. We need delivery by next week.",
        sender="buyer@company.com"
    )
    
    print(f"   Is PO: {classification.get('is_po')}")
    print(f"   Confidence: {classification.get('confidence')}")
    print(f"   Category: {classification.get('category')}")
    print(f"   Reason: {classification.get('reason')}")
    
    # Test 4: Response Email Generation
    print("\n[Test 4] Generating response email...")
    
    inventory_status = [
        {"name": "Steel Bolts M10x50mm", "available": True, "qty_available": 500},
        {"name": "Hex Nuts M10", "available": True, "qty_available": 500},
        {"name": "Spring Washers M10", "available": True, "qty_available": 800},
        {"name": "Bearing SKF 6205", "available": False, "qty_available": 0},
    ]
    
    response_email = client.generate_response_email(po_data, inventory_status)
    print("\n   📧 Generated Email:")
    print("   " + "-" * 50)
    print("   " + response_email.replace("\n", "\n   "))
    print("   " + "-" * 50)
    
    print("\n" + "=" * 60)
    print("✅ All tests completed!")
    print("=" * 60)