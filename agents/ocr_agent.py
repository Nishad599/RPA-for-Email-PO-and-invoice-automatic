"""
OCR Agent using Ollama Vision Model
Extracts text from PDFs, DOCX, and images using local LLM
"""

import os
import base64
import requests
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

# Optional imports - will check availability
try:
    import fitz  # PyMuPDF for PDF handling
    PYMUPDF_AVAILABLE = True
except ImportError:
    PYMUPDF_AVAILABLE = False

try:
    from docx import Document  # python-docx for DOCX
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False


@dataclass
class ExtractionResult:
    """Result of text extraction"""
    success: bool
    text: str
    extraction_method: str
    error: str = ""
    pages_processed: int = 0


class OCRAgent:
    """
    OCR Agent that uses Ollama Vision for extraction
    
    Supports:
    - PDF: Converts pages to images, sends to Ollama Vision
    - DOCX: Direct text extraction with python-docx
    - Images (JPG, PNG, BMP): Sends directly to Ollama Vision
    """
    
    def __init__(
        self,
        ollama_url: str = None,
        vision_model: str = None
    ):
        self.ollama_url = ollama_url or os.getenv("OLLAMA_URL", "http://localhost:11434")
        # Use vision model for OCR - llama3.2-vision, llava, bakllava, etc.
        self.vision_model = vision_model or os.getenv("OLLAMA_VISION_MODEL", "llama3.2-vision")
        self.timeout = 120  # Longer timeout for vision models
        
        self.supported_extensions = {
            'pdf': ['.pdf'],
            'docx': ['.docx', '.doc'],
            'image': ['.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp']
        }
    
    def get_status(self) -> dict:
        """Check availability of extraction methods"""
        return {
            "pdf_extraction": PYMUPDF_AVAILABLE,
            "docx_extraction": DOCX_AVAILABLE,
            "image_processing": PIL_AVAILABLE,
            "ollama_vision": self._check_ollama_vision()
        }
    
    def _check_ollama_vision(self) -> bool:
        """Check if Ollama vision model is available"""
        try:
            response = requests.get(f"{self.ollama_url}/api/tags", timeout=5)
            if response.status_code == 200:
                models = response.json().get("models", [])
                model_names = [m["name"] for m in models]
                # Check if vision model is available
                return any(self.vision_model in name for name in model_names)
        except:
            pass
        return False
    
    def extract(self, filepath: str) -> ExtractionResult:
        """
        Main extraction method - routes to appropriate handler
        
        Args:
            filepath: Path to the file to extract text from
            
        Returns:
            ExtractionResult with extracted text or error
        """
        if not os.path.exists(filepath):
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="none",
                error=f"File not found: {filepath}"
            )
        
        ext = Path(filepath).suffix.lower()
        
        # Route to appropriate extractor
        if ext in self.supported_extensions['pdf']:
            return self._extract_from_pdf(filepath)
        elif ext in self.supported_extensions['docx']:
            return self._extract_from_docx(filepath)
        elif ext in self.supported_extensions['image']:
            return self._extract_from_image(filepath)
        else:
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="none",
                error=f"Unsupported file type: {ext}"
            )
    
    def _extract_from_docx(self, filepath: str) -> ExtractionResult:
        """Extract text from DOCX files directly"""
        if not DOCX_AVAILABLE:
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="docx",
                error="python-docx not installed. Run: pip install python-docx"
            )
        
        try:
            doc = Document(filepath)
            text_parts = []
            
            # Extract paragraphs
            for para in doc.paragraphs:
                if para.text.strip():
                    text_parts.append(para.text)
            
            # Extract tables
            for table in doc.tables:
                for row in table.rows:
                    row_text = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if row_text:
                        text_parts.append(" | ".join(row_text))
            
            full_text = "\n".join(text_parts)
            
            return ExtractionResult(
                success=True,
                text=full_text,
                extraction_method="docx_direct",
                pages_processed=1
            )
            
        except Exception as e:
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="docx",
                error=f"DOCX extraction failed: {str(e)}"
            )
    
    def _extract_from_pdf(self, filepath: str) -> ExtractionResult:
        """
        Extract text from PDF
        Strategy:
        1. Try direct text extraction first (for digital PDFs)
        2. If no text found, convert to images and use Ollama Vision
        """
        if not PYMUPDF_AVAILABLE:
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="pdf",
                error="PyMuPDF not installed. Run: pip install pymupdf"
            )
        
        try:
            doc = fitz.open(filepath)
            all_text = []
            
            # First, try direct text extraction
            for page_num, page in enumerate(doc):
                text = page.get_text()
                if text.strip():
                    all_text.append(f"--- Page {page_num + 1} ---\n{text}")
            
            # If we got text, return it
            if all_text:
                doc.close()
                return ExtractionResult(
                    success=True,
                    text="\n\n".join(all_text),
                    extraction_method="pdf_direct",
                    pages_processed=len(all_text)
                )
            
            # No text found - PDF might be scanned, use Ollama Vision
            print("   📷 PDF appears to be scanned, using Ollama Vision...")
            
            vision_texts = []
            for page_num, page in enumerate(doc):
                # Convert page to image
                pix = page.get_pixmap(dpi=150)
                img_data = pix.tobytes("png")
                
                # Send to Ollama Vision
                result = self._extract_with_ollama_vision(img_data)
                if result:
                    vision_texts.append(f"--- Page {page_num + 1} ---\n{result}")
            
            doc.close()
            
            if vision_texts:
                return ExtractionResult(
                    success=True,
                    text="\n\n".join(vision_texts),
                    extraction_method="pdf_ollama_vision",
                    pages_processed=len(vision_texts)
                )
            else:
                return ExtractionResult(
                    success=False,
                    text="",
                    extraction_method="pdf_ollama_vision",
                    error="Vision extraction returned no text"
                )
                
        except Exception as e:
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="pdf",
                error=f"PDF extraction failed: {str(e)}"
            )
    
    def _extract_from_image(self, filepath: str) -> ExtractionResult:
        """Extract text from image using Ollama Vision"""
        try:
            with open(filepath, "rb") as f:
                img_data = f.read()
            
            text = self._extract_with_ollama_vision(img_data)
            
            if text:
                return ExtractionResult(
                    success=True,
                    text=text,
                    extraction_method="ollama_vision",
                    pages_processed=1
                )
            else:
                return ExtractionResult(
                    success=False,
                    text="",
                    extraction_method="ollama_vision",
                    error="Vision model returned empty response"
                )
                
        except Exception as e:
            return ExtractionResult(
                success=False,
                text="",
                extraction_method="image",
                error=f"Image extraction failed: {str(e)}"
            )
    
    def _extract_with_ollama_vision(self, image_data: bytes) -> Optional[str]:
        """
        Send image to Ollama Vision model for text extraction
        
        Args:
            image_data: Raw image bytes (PNG/JPEG)
            
        Returns:
            Extracted text or None if failed
        """
        # Convert image to base64
        img_base64 = base64.b64encode(image_data).decode('utf-8')
        
        prompt = """Extract ALL text from this image. 
This appears to be a business document (possibly a Purchase Order, Invoice, or Quote).

Instructions:
1. Extract every piece of text you can see
2. Preserve the structure and layout as much as possible
3. Include all numbers, dates, prices, item names, quantities
4. Include company names, addresses, contact information
5. Do NOT summarize - extract the actual text verbatim

Return ONLY the extracted text, no explanations."""

        payload = {
            "model": self.vision_model,
            "prompt": prompt,
            "images": [img_base64],
            "stream": False,
            "options": {
                "temperature": 0.1,
                "num_predict": 4096
            }
        }
        
        try:
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                json=payload,
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                result = response.json()
                return result.get("response", "").strip()
            else:
                print(f"   ⚠️ Ollama Vision error: {response.status_code}")
                return None
                
        except requests.exceptions.Timeout:
            print(f"   ⚠️ Vision request timed out after {self.timeout}s")
            return None
        except Exception as e:
            print(f"   ⚠️ Vision extraction error: {e}")
            return None


# Factory function
def get_ocr_agent() -> OCRAgent:
    """Get configured OCR agent"""
    return OCRAgent()


# ============================================================
# TESTING
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("OCR Agent Test - Ollama Vision Integration")
    print("=" * 60)
    
    agent = OCRAgent()
    
    # Check status
    print("\n[Status Check]")
    status = agent.get_status()
    for method, available in status.items():
        print(f"   {'✅' if available else '❌'} {method}")
    
    if not status['ollama_vision']:
        print(f"\n⚠️ Vision model '{agent.vision_model}' not found!")
        print("   Install with: ollama pull llama3.2-vision")
        print("   Or set OLLAMA_VISION_MODEL in .env to your vision model")
    
    # Test with a sample file if provided
    import sys
    if len(sys.argv) > 1:
        test_file = sys.argv[1]
        print(f"\n[Testing extraction on: {test_file}]")
        result = agent.extract(test_file)
        print(f"   Success: {result.success}")
        print(f"   Method: {result.extraction_method}")
        print(f"   Pages: {result.pages_processed}")
        if result.success:
            print(f"   Text preview: {result.text[:500]}...")
        else:
            print(f"   Error: {result.error}")
    
    print("\n" + "=" * 60)
    print("Test complete!")
    print("=" * 60)
