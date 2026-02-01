# 🚀 AI Purchase Order (PO) Processor v3.2

An automated end-to-end system for processing Purchase Orders, managing inventory, and generating/sending invoices using AI.

## ✨ Features

- **Automated Inbox Scanning**: Automatically scans your Gmail/IMAP inbox for new POs.
- **AI Extraction**: Uses Ollama (Llama 3/Mistral) to extract customer details, PO numbers, and line items from unstructured emails.
- **Inventory Matching**: Automatically checks stock levels in a SQLite database and flags out-of-stock items.
- **Automatic Invoice Generation**: Generates professional HTML invoices with automatic SKU enrichment and HSN codes.
- **Auto-Reply & Emailing**: Sends replies with PDF/HTML invoices attached directly to the customer.
- **Admin Dashboard**: A sleek, dark-themed dashboard to track total orders, revenue, and invoice status.
- **Chrome Extension**: A powerful companion that adds a "Process PO" button directly inside Gmail.

---

## 🛠️ Setup Instructions

### 1. Prerequisites
- **Python 3.8+**
- **Ollama** installed and running (with `llama3` or `mistral` model)
- **Chrome Browser** (for the extension)

### 2. Installation
```bash
# Clone the repository
git clone <repo-url>
cd email_bot

# Install dependencies
pip install -r requirements.txt
```

### 3. Configuration
Create a `.env` file in the root directory:
```env
EMAIL_ADDRESS=your-email@gmail.com
EMAIL_PASSWORD=your-app-password
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
IMAP_SERVER=imap.gmail.com
```
> [!IMPORTANT]
> Use a **Gmail App Password**, not your regular password. Enable 2FA first.

### 4. Running the Server
```bash
python api_server_v3.py
```
- API: [http://127.0.0.1:8001](http://127.0.0.1:8001)
- Admin Dashboard: [http://127.0.0.1:8001/admin](http://127.0.0.1:8001/admin)
- API Docs: [http://127.0.0.1:8001/docs](http://127.0.0.1:8001/docs)

### 5. Installing the Chrome Extension
1. Open Chrome and go to `chrome://extensions/`
2. Enable **Developer Mode** (top right)
3. Click **Load unpacked**
4. Select the `chrome_extension` folder in this project

---

## 📈 Troubleshooting
- **No POs found?** Ensure the subject contains "Purchase Order", "PO#", or "RFQ".
- **Ollama Error?** Ensure Ollama is running (`ollama serve`) and you have pulled the model (`ollama pull llama3`).
- **Email failed?** Check your `.env` credentials and ensure App Passwords are used.

## 📄 License
MIT License - Developed for AI Automation.
