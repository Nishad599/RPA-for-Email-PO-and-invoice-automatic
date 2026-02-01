# 🔄 PO Processor System Workflow

This document details the step-by-step technical process of the PO Processor system.

## 🏗️ Architecture Overview

The system consists of three main layers:
1. **Frontend**: Chrome Extension (Content Script + Popup)
2. **Backend**: FastAPI Server (Python)
3. **Intelligence**: Ollama AI (LLM) + SQLite (Inventory & Orders)

---

## 🏎️ Process Flow: Inbox Scanning

When you click **"Scan Inbox"** in the companion extension:

```mermaid
sequenceDiagram
    participant User as User (Chrome)
    participant API as FastAPI Server
    participant IMAP as Email Server (IMAP)
    participant AI as Ollama (LLM)
    participant DB as SQLite (Orders)

    User->>API: POST /scan-inbox (auto_process=true)
    API->>IMAP: Search (Last 7 Days)
    IMAP-->>API: List of Emails
    API->>API: Filter subjects (PO#, Purchase Order, etc.)
    
    loop for each PO email
        API->>AI: Extract PO Data (JSON)
        AI-->>API: {customer, items, po_number}
        API->>API: Match Inventory Items
        API->>API: Generate HTML Invoice
        API->>IMAP: Send SMTP Reply (with Invoice)
        API->>DB: Save Order Record
    end
    
    API-->>User: Processing Results Summary
```

## ⚡ Process Flow: Manual Gmail Link

When you click the **"⚡ Process PO"** button injected into Gmail:

1. **Extraction**: `content.js` scans the Gmail DOM to find the Subject, Sender, and Email Body.
2. **Dispatch**: Sends the raw text to the FastAPI `/process-complete` endpoint.
3. **Inference**: Ollama parses the unstructured email body into structured PO line items.
4. **Validation**: Server checks `inventory.db` to see if items are in stock and attaches SKUs/HSN codes.
5. **Generation**: An HTML invoice is rendered using a template.
6. **Interaction**: The user can then click **"Send Reply"** or **"Download"** directly from the extension popup.

---

## 🗄️ Database Schema

### `inventory.db`
Matches products based on descriptions found in emails.
- `sku`: Unique ID
- `item_name`: Searchable name
- `current_stock`: Availability check
- `unit_price`: For invoice calculation

### `orders.db`
Tracks every processed transaction.
- `customer_name`: Extracted name
- `total_amount`: Calculated sum
- `invoice_path`: Local path to generated file
- `invoice_sent`: Status of auto-reply

---

## 🔒 Security & Performance
- **Local AI**: All data processing remains on your machine via Ollama.
- **Form Data**: Large email bodies are sent as multipart/form-data to prevent payload limits.
- **Caching**: Extension caches the last processed result until the next action.
