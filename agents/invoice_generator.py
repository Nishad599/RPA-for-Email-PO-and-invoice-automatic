"""
Invoice Generator Agent
Creates professional PDF invoices using ReportLab
"""

import os
from datetime import datetime
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm, inch
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
from reportlab.lib import colors
from dotenv import load_dotenv

load_dotenv()


@dataclass
class InvoiceItem:
    """Single invoice line item"""
    name: str
    quantity: float
    unit: str
    unit_price: float
    hsn_code: str = ""
    
    @property
    def total(self) -> float:
        return self.quantity * self.unit_price


@dataclass
class InvoiceData:
    """Complete invoice data"""
    # Invoice Details
    invoice_number: str
    invoice_date: str
    po_number: str
    po_date: str
    
    # Seller Details (Your Company)
    seller_name: str
    seller_address: str
    seller_gstin: str
    seller_phone: str
    seller_email: str
    
    # Buyer Details
    buyer_name: str
    buyer_address: str
    buyer_gstin: str
    buyer_phone: str
    buyer_email: str
    contact_person: str
    
    # Items
    items: List[InvoiceItem]
    
    # Totals
    subtotal: float = 0.0
    cgst_rate: float = 9.0
    sgst_rate: float = 9.0
    cgst_amount: float = 0.0
    sgst_amount: float = 0.0
    grand_total: float = 0.0
    
    # Other
    payment_terms: str = ""
    notes: str = ""
    
    def calculate_totals(self):
        """Calculate all totals from items"""
        self.subtotal = sum(item.total for item in self.items)
        self.cgst_amount = self.subtotal * (self.cgst_rate / 100)
        self.sgst_amount = self.subtotal * (self.sgst_rate / 100)
        self.grand_total = self.subtotal + self.cgst_amount + self.sgst_amount


class InvoiceGenerator:
    """
    Generates professional PDF invoices
    """
    
    def __init__(self, output_dir: str = None):
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.output_dir = output_dir or os.path.join(project_root, "data", "invoices")
        os.makedirs(self.output_dir, exist_ok=True)
        
        # Company details from environment
        self.company_name = os.getenv("COMPANY_NAME", "Your Company Name")
        self.company_address = os.getenv("COMPANY_ADDRESS", "Your Company Address")
        self.company_gstin = os.getenv("COMPANY_GSTIN", "")
        self.company_phone = os.getenv("COMPANY_PHONE", "")
        self.company_email = os.getenv("COMPANY_EMAIL", "")
        
        # Colors
        self.primary_color = HexColor("#1a365d")  # Dark blue
        self.accent_color = HexColor("#2563eb")   # Bright blue
        self.light_gray = HexColor("#f3f4f6")
        
        self.styles = getSampleStyleSheet()
    
    def generate_invoice_number(self) -> str:
        """Generate unique invoice number"""
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        return f"INV-{timestamp}"
    
    def create_invoice(
        self,
        po_data: Dict[str, Any],
        available_items: List[Dict[str, Any]]
    ) -> str:
        """
        Create invoice from PO data
        
        Args:
            po_data: Extracted PO data with customer details
            available_items: List of items that are available (from inventory check)
            
        Returns:
            Path to generated PDF
        """
        # Build invoice data
        invoice = InvoiceData(
            invoice_number=self.generate_invoice_number(),
            invoice_date=datetime.now().strftime("%Y-%m-%d"),
            po_number=po_data.get('po_number', ''),
            po_date=po_data.get('po_date', ''),
            
            # Seller (Your company)
            seller_name=self.company_name,
            seller_address=self.company_address,
            seller_gstin=self.company_gstin,
            seller_phone=self.company_phone,
            seller_email=self.company_email,
            
            # Buyer
            buyer_name=po_data.get('customer_name', ''),
            buyer_address=po_data.get('billing_address', po_data.get('customer_address', '')),
            buyer_gstin=po_data.get('customer_gstin', ''),
            buyer_phone=po_data.get('customer_phone', ''),
            buyer_email=po_data.get('customer_email', ''),
            contact_person=po_data.get('contact_person', ''),
            
            # Items
            items=[
                InvoiceItem(
                    name=item.get('name', ''),
                    quantity=float(item.get('quantity', 0)),
                    unit=item.get('unit', 'pcs'),
                    unit_price=float(item.get('unit_price', 0)),
                    hsn_code=item.get('hsn_code', '')
                )
                for item in available_items
            ],
            
            payment_terms=po_data.get('payment_terms', 'Net 30'),
            notes=po_data.get('notes', '')
        )
        
        invoice.calculate_totals()
        
        return self._generate_pdf(invoice)
    
    def _generate_pdf(self, invoice: InvoiceData) -> str:
        """Generate the actual PDF file"""
        filename = f"{invoice.invoice_number}.pdf"
        filepath = os.path.join(self.output_dir, filename)
        
        doc = SimpleDocTemplate(
            filepath,
            pagesize=A4,
            rightMargin=15*mm,
            leftMargin=15*mm,
            topMargin=15*mm,
            bottomMargin=15*mm
        )
        
        elements = []
        
        # ===== HEADER =====
        header_style = ParagraphStyle(
            'Header',
            parent=self.styles['Heading1'],
            fontSize=24,
            textColor=self.primary_color,
            spaceAfter=5
        )
        
        elements.append(Paragraph(invoice.seller_name, header_style))
        elements.append(Paragraph(invoice.seller_address, self.styles['Normal']))
        if invoice.seller_gstin:
            elements.append(Paragraph(f"GSTIN: {invoice.seller_gstin}", self.styles['Normal']))
        elements.append(Spacer(1, 10*mm))
        
        # ===== INVOICE TITLE =====
        title_style = ParagraphStyle(
            'InvoiceTitle',
            parent=self.styles['Heading1'],
            fontSize=18,
            textColor=self.accent_color,
            alignment=TA_CENTER
        )
        elements.append(Paragraph("TAX INVOICE", title_style))
        elements.append(Spacer(1, 5*mm))
        
        # ===== INVOICE DETAILS & CUSTOMER =====
        details_data = [
            ["Invoice No:", invoice.invoice_number, "Bill To:", invoice.buyer_name],
            ["Invoice Date:", invoice.invoice_date, "Address:", invoice.buyer_address[:40] + "..." if len(invoice.buyer_address) > 40 else invoice.buyer_address],
            ["PO Number:", invoice.po_number, "GSTIN:", invoice.buyer_gstin],
            ["PO Date:", invoice.po_date, "Contact:", invoice.contact_person],
        ]
        
        details_table = Table(details_data, colWidths=[25*mm, 45*mm, 25*mm, 80*mm])
        details_table.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTNAME', (2, 0), (2, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('TEXTCOLOR', (0, 0), (-1, -1), black),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        elements.append(details_table)
        elements.append(Spacer(1, 8*mm))
        
        # ===== ITEMS TABLE =====
        items_header = ["#", "Description", "HSN", "Qty", "Unit", "Rate", "Amount"]
        items_data = [items_header]
        
        for i, item in enumerate(invoice.items, 1):
            items_data.append([
                str(i),
                item.name[:35] + "..." if len(item.name) > 35 else item.name,
                item.hsn_code,
                f"{item.quantity:.0f}",
                item.unit,
                f"{item.unit_price:,.2f}",
                f"{item.total:,.2f}"
            ])
        
        items_table = Table(
            items_data,
            colWidths=[10*mm, 60*mm, 20*mm, 15*mm, 15*mm, 25*mm, 30*mm]
        )
        items_table.setStyle(TableStyle([
            # Header
            ('BACKGROUND', (0, 0), (-1, 0), self.primary_color),
            ('TEXTCOLOR', (0, 0), (-1, 0), white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            # Body
            ('FONTSIZE', (0, 1), (-1, -1), 9),
            ('ALIGN', (0, 1), (0, -1), 'CENTER'),
            ('ALIGN', (3, 1), (3, -1), 'CENTER'),
            ('ALIGN', (4, 1), (4, -1), 'CENTER'),
            ('ALIGN', (5, 1), (-1, -1), 'RIGHT'),
            # Alternating rows
            ('BACKGROUND', (0, 1), (-1, -1), white),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [white, self.light_gray]),
            # Grid
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(items_table)
        elements.append(Spacer(1, 5*mm))
        
        # ===== TOTALS =====
        totals_data = [
            ["", "", "", "", "", "Subtotal:", f"Rs. {invoice.subtotal:,.2f}"],
            ["", "", "", "", "", f"CGST ({invoice.cgst_rate}%):", f"Rs. {invoice.cgst_amount:,.2f}"],
            ["", "", "", "", "", f"SGST ({invoice.sgst_rate}%):", f"Rs. {invoice.sgst_amount:,.2f}"],
            ["", "", "", "", "", "Grand Total:", f"Rs. {invoice.grand_total:,.2f}"],
        ]
        
        totals_table = Table(
            totals_data,
            colWidths=[10*mm, 60*mm, 20*mm, 15*mm, 15*mm, 25*mm, 30*mm]
        )
        totals_table.setStyle(TableStyle([
            ('FONTNAME', (5, 0), (5, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (5, 0), (-1, -1), 9),
            ('ALIGN', (5, 0), (-1, -1), 'RIGHT'),
            ('FONTNAME', (5, 3), (-1, 3), 'Helvetica-Bold'),
            ('FONTSIZE', (5, 3), (-1, 3), 11),
            ('BACKGROUND', (5, 3), (-1, 3), self.light_gray),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(totals_table)
        elements.append(Spacer(1, 10*mm))
        
        # ===== PAYMENT TERMS && NOTES =====
        if invoice.payment_terms:
            elements.append(Paragraph(f"<b>Payment Terms:</b> {invoice.payment_terms}", self.styles['Normal']))
        if invoice.notes:
            elements.append(Paragraph(f"<b>Notes:</b> {invoice.notes}", self.styles['Normal']))
        
        elements.append(Spacer(1, 15*mm))
        
        # ===== FOOTER =====
        footer_style = ParagraphStyle(
            'Footer',
            parent=self.styles['Normal'],
            fontSize=8,
            textColor=colors.grey,
            alignment=TA_CENTER
        )
        elements.append(Paragraph("This is a computer-generated invoice.", footer_style))
        
        # Build PDF
        doc.build(elements)
        
        return filepath


def get_invoice_generator() -> InvoiceGenerator:
    """Factory function"""
    return InvoiceGenerator()


# ============================================================
# TESTING
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("Invoice Generator Test")
    print("=" * 60)
    
    generator = InvoiceGenerator()
    
    # Test with sample data
    sample_po = {
        'customer_name': 'Atishri Plastics Pvt Limited',
        'customer_gstin': '27AABCA1234L1Z5',
        'contact_person': 'Mr. Rajesh Kumar',
        'customer_phone': '+91 98765 43210',
        'customer_email': 'rajesh@atishri.com',
        'billing_address': 'Plot D-79, TTC MIDC Turbhe, Navi Mumbai, Maharashtra 400703',
        'po_number': 'PO-2025-001234',
        'po_date': '2025-01-29',
        'payment_terms': 'Net 30',
        'notes': 'Urgent delivery required'
    }
    
    sample_items = [
        {'name': 'TLH225 L pot', 'quantity': 1, 'unit': 'pcs', 'unit_price': 1500.00, 'hsn_code': '8483'},
        {'name': 'Filter ser 3', 'quantity': 2, 'unit': 'nos', 'unit_price': 7670.00, 'hsn_code': '8421'},
        {'name': 'o/p card', 'quantity': 2, 'unit': 'nos', 'unit_price': 1170.00, 'hsn_code': '8534'},
        {'name': 'I/P card', 'quantity': 2, 'unit': 'nos', 'unit_price': 5000.00, 'hsn_code': '8534'},
    ]
    
    print("\n[Generating Invoice]")
    filepath = generator.create_invoice(sample_po, sample_items)
    print(f"   Invoice saved to: {filepath}")
    
    print("\n" + "=" * 60)
    print("Test complete!")
    print("=" * 60)
