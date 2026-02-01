/**
 * PO Processor - Popup Script v3.1
 * Fixed auto-reply checkbox
 */

const API_BASE = 'http://127.0.0.1:8001';

let els = {};
let currentResult = null;

// =========================================
// API Calls
// =========================================

async function apiCall(endpoint, method = 'GET', body = null, isForm = false) {
    const options = { method, headers: {} };

    if (body && method !== 'GET') {
        if (isForm) {
            const formData = new URLSearchParams();
            for (const [k, v] of Object.entries(body)) {
                formData.append(k, String(v ?? ''));
            }
            options.headers['Content-Type'] = 'application/x-www-form-urlencoded';
            options.body = formData.toString();
        } else {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
    }

    console.log(`API Call: ${method} ${endpoint}`, body);

    const response = await fetch(`${API_BASE}${endpoint}`, options);
    if (!response.ok) throw new Error(`Server error: ${response.status}`);
    return response.json();
}

async function checkHealth() {
    try {
        const data = await apiCall('/health');
        updateStatus(true, data);
        return data;
    } catch (e) {
        updateStatus(false, null);
        return null;
    }
}

// =========================================
// UI Updates
// =========================================

function updateStatus(connected, data) {
    const dot = els.serverStatus?.querySelector('.status-dot');
    const text = els.serverStatus?.querySelector('.status-text');

    if (connected) {
        dot.className = 'status-dot connected';
        text.textContent = 'Connected';

        if (data?.components) {
            els.ollamaStatus.textContent = data.components.ollama ? '✓ Ready' : '✗ Off';
            els.ollamaStatus.className = `info-value ${data.components.ollama ? 'success' : 'error'}`;

            els.emailStatus.textContent = data.components.email ? '✓ Ready' : '✗ Off';
            els.emailStatus.className = `info-value ${data.components.email ? 'success' : 'error'}`;

            if (data.components.inventory) {
                els.inventoryStatus.textContent = `${data.components.inventory.total_items} items`;
                els.inventoryStatus.className = 'info-value success';
            }
        }
    } else {
        dot.className = 'status-dot disconnected';
        text.textContent = 'Disconnected';
        els.ollamaStatus.textContent = '—';
        els.emailStatus.textContent = '—';
        els.inventoryStatus.textContent = '—';
    }
}

function updateProgress(step, message) {
    const steps = els.progressSteps?.querySelectorAll('.step');
    if (els.progressFill) els.progressFill.style.width = `${(step / 5) * 100}%`;
    if (els.statusMessage) {
        els.statusMessage.textContent = message;
        els.statusMessage.style.color = '#94a3b8';
    }

    steps?.forEach((el, i) => {
        if (i + 1 < step) el.className = 'step complete';
        else if (i + 1 === step) el.className = 'step active';
        else el.className = 'step';
    });
}

function showProcessing() {
    els.processingSection.style.display = 'block';
    els.resultsSection.style.display = 'none';
    els.processCurrentBtn.disabled = true;
}

function showResults(result) {
    currentResult = result;
    els.processingSection.style.display = 'none';
    els.resultsSection.style.display = 'block';
    els.processCurrentBtn.disabled = false;

    els.resultCustomer.textContent = result.po_data?.customer_name || 'Unknown';
    els.resultPONumber.textContent = result.po_data?.po_number || 'N/A';

    const avail = result.inventory?.available?.length || 0;
    const unavail = result.inventory?.unavailable?.length || 0;
    els.resultItems.textContent = `${avail}/${avail + unavail} available`;

    if (result.invoice?.generated) {
        els.resultInvoice.textContent = result.invoice.name || 'Generated';
        els.downloadInvoiceBtn.style.display = 'inline-flex';
    } else {
        els.resultInvoice.textContent = 'Not generated';
        els.downloadInvoiceBtn.style.display = 'none';
    }

    // Show email status
    if (result.email?.sent) {
        els.resultEmail.textContent = `✓ Sent to ${result.email.to}`;
        els.resultEmail.style.color = '#10b981';
        els.sendReplyBtn.style.display = 'none';
    } else if (result.email?.error) {
        els.resultEmail.textContent = `✗ ${result.email.error}`;
        els.resultEmail.style.color = '#ef4444';
        els.sendReplyBtn.style.display = 'inline-flex';
    } else {
        els.resultEmail.textContent = 'Not sent (use checkbox for auto-send)';
        els.resultEmail.style.color = '#94a3b8';
        els.sendReplyBtn.style.display = result.invoice?.generated ? 'inline-flex' : 'none';
    }
}

function showError(msg) {
    if (els.statusMessage) {
        els.statusMessage.textContent = `Error: ${msg}`;
        els.statusMessage.style.color = '#ef4444';
    }
    els.processCurrentBtn.disabled = false;
}

// =========================================
// Gmail Integration
// =========================================

async function getEmailFromGmail() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

    if (!tab?.url?.includes('mail.google.com')) {
        throw new Error('Open Gmail first');
    }

    return new Promise((resolve, reject) => {
        chrome.tabs.sendMessage(tab.id, { action: 'getEmailData' }, (response) => {
            if (chrome.runtime.lastError) {
                reject(new Error('Refresh Gmail and try again'));
                return;
            }
            if (response?.success && response.data?.body) {
                resolve(response.data);
            } else {
                reject(new Error('Open an email first'));
            }
        });
    });
}

// =========================================
// Event Handlers
// =========================================

async function handleProcessClick() {
    try {
        showProcessing();
        updateProgress(1, 'Extracting email...');

        const emailData = await getEmailFromGmail();
        console.log('Email extracted:', emailData);

        updateProgress(2, 'Extracting PO data...');

        // Get auto-reply checkbox value
        const autoReply = els.autoReplyCheckbox?.checked === true;
        console.log('Auto-reply enabled:', autoReply);

        updateProgress(3, 'Checking inventory...');

        // Make API call with auto_reply as string "true" or "false"
        const result = await apiCall('/process-complete', 'POST', {
            email_subject: emailData.subject || '',
            email_sender: emailData.sender || '',
            email_body: emailData.body || '',
            email_date: emailData.date || '',
            auto_reply: autoReply ? 'true' : 'false'
        }, true);

        console.log('Result:', result);

        if (autoReply && result.email?.sent) {
            updateProgress(5, 'Email sent!');
        } else {
            updateProgress(4, 'Complete!');
        }

        setTimeout(() => showResults(result), 300);

    } catch (error) {
        console.error('Error:', error);
        showError(error.message);
    }
}

async function handleSendReplyClick() {
    // Get invoice path - it might be in different places
    let invoicePath = currentResult?.invoice?.path;
    let invoiceName = currentResult?.invoice?.name;

    // If we have a name but no path, construct the path request
    if (!invoicePath && invoiceName) {
        // The server can look up the invoice by name
        invoicePath = invoiceName;
    }

    // If still no invoice info, try to get from download_url
    if (!invoicePath && currentResult?.invoice?.download_url) {
        // Extract filename from download URL
        const match = currentResult.invoice.download_url.match(/\/download-invoice\/(.+)$/);
        if (match) {
            invoicePath = match[1];
        }
    }

    if (!invoicePath && !currentResult?.invoice?.generated) {
        alert('No invoice to attach!');
        return;
    }

    els.sendReplyBtn.disabled = true;
    els.sendReplyBtn.textContent = '📤 Sending...';

    try {
        // Get recipient email
        let recipient = currentResult.po_data?.customer_email || '';
        if (!recipient) {
            // Try to extract from the original email
            const emailData = await getEmailFromGmail();
            const match = emailData.sender?.match(/[\w.-]+@[\w.-]+\.\w+/);
            recipient = match ? match[0] : '';
        }

        if (!recipient) {
            alert('No recipient email found!');
            return;
        }

        const body = `<p>Dear ${currentResult.po_data?.customer_name || 'Customer'},</p>
<p>Thank you for your PO <strong>${currentResult.po_data?.po_number}</strong>.</p>
<p>Please find the invoice attached.</p>
<p>Best regards,<br>MoltBot Industries</p>`;

        const result = await apiCall('/send-reply', 'POST', {
            to_email: recipient,
            subject: `Re: Invoice for PO ${currentResult.po_data?.po_number}`,
            body: body,
            invoice_path: invoicePath
        });

        if (result.success) {
            els.resultEmail.textContent = `✓ Sent to ${recipient}`;
            els.resultEmail.style.color = '#10b981';
            els.sendReplyBtn.style.display = 'none';
        } else {
            els.resultEmail.textContent = `✗ ${result.error}`;
            els.resultEmail.style.color = '#ef4444';
        }
    } catch (e) {
        els.resultEmail.textContent = `✗ ${e.message}`;
        els.resultEmail.style.color = '#ef4444';
    } finally {
        els.sendReplyBtn.disabled = false;
        els.sendReplyBtn.textContent = '📤 Send Reply';
    }
}

function handleDownloadClick() {
    if (currentResult?.invoice?.download_url) {
        chrome.tabs.create({ url: `${API_BASE}${currentResult.invoice.download_url}` });
    }
}

// =========================================
// Initialize
// =========================================

document.addEventListener('DOMContentLoaded', () => {
    els = {
        serverStatus: document.getElementById('serverStatus'),
        processCurrentBtn: document.getElementById('processCurrentBtn'),
        scanInboxBtn: document.getElementById('scanInboxBtn'),
        viewInvoicesBtn: document.getElementById('viewInvoicesBtn'),
        adminDashboardBtn: document.getElementById('adminDashboardBtn'),
        processingSection: document.getElementById('processingSection'),
        progressFill: document.getElementById('progressFill'),
        progressSteps: document.getElementById('progressSteps'),
        statusMessage: document.getElementById('statusMessage'),
        resultsSection: document.getElementById('resultsSection'),
        resultCustomer: document.getElementById('resultCustomer'),
        resultPONumber: document.getElementById('resultPONumber'),
        resultItems: document.getElementById('resultItems'),
        resultInvoice: document.getElementById('resultInvoice'),
        resultEmail: document.getElementById('resultEmail'),
        downloadInvoiceBtn: document.getElementById('downloadInvoiceBtn'),
        sendReplyBtn: document.getElementById('sendReplyBtn'),
        autoReplyCheckbox: document.getElementById('autoReplyCheckbox'),
        ollamaStatus: document.getElementById('ollamaStatus'),
        emailStatus: document.getElementById('emailStatus'),
        inventoryStatus: document.getElementById('inventoryStatus')
    };

    // Event listeners
    els.processCurrentBtn?.addEventListener('click', handleProcessClick);
    els.scanInboxBtn?.addEventListener('click', handleScanInboxClick);
    els.downloadInvoiceBtn?.addEventListener('click', handleDownloadClick);
    els.sendReplyBtn?.addEventListener('click', handleSendReplyClick);
    els.viewInvoicesBtn?.addEventListener('click', () => chrome.tabs.create({ url: `${API_BASE}/docs` }));
    els.adminDashboardBtn?.addEventListener('click', () => chrome.tabs.create({ url: `${API_BASE}/admin` }));

    // Initial health check
    checkHealth();
    setInterval(checkHealth, 30000);
});

// =========================================
// Scan Inbox Handler
// =========================================

async function handleScanInboxClick() {
    const btn = els.scanInboxBtn;
    if (!btn) return;

    const originalText = btn.innerHTML;
    btn.innerHTML = '<span class="btn-icon">⏳</span> Scanning...';
    btn.disabled = true;

    try {
        showProcessing();
        updateProgress(1, 'Connecting to inbox...');

        // Call scan-inbox with auto_process=true to automatically process found emails
        const result = await apiCall('/scan-inbox?limit=20&auto_process=true', 'POST');

        updateProgress(5, 'Complete!');

        if (result.emails_found === 0) {
            if (els.statusMessage) {
                els.statusMessage.textContent = 'No PO emails found in inbox';
                els.statusMessage.style.color = '#f59e0b';
            }
        } else {
            if (els.statusMessage) {
                els.statusMessage.textContent = `Found & processed ${result.emails_found} PO email(s)`;
                els.statusMessage.style.color = '#10b981';
            }
        }

        // Show summary after a delay
        setTimeout(() => {
            els.processingSection.style.display = 'none';
            if (result.processed && result.processed.length > 0) {
                // Show the first processed result
                const first = result.processed[0];
                showResults({
                    po_data: {
                        customer_name: first.customer,
                        customer_email: first.customer_email || '',
                        po_number: first.po_number
                    },
                    inventory: {
                        available: Array(first.items_available || 0).fill({}),
                        unavailable: []
                    },
                    invoice: {
                        generated: first.invoice_generated,
                        name: first.invoice_name,
                        download_url: first.invoice_name ? `/download-invoice/${first.invoice_name}` : null
                    },
                    email: {
                        sent: first.email_sent,
                        to: first.customer_email
                    }
                });
            }
        }, 1500);

    } catch (error) {
        console.error('Scan inbox error:', error);
        showError(error.message);
    } finally {
        btn.innerHTML = originalText;
        btn.disabled = false;
    }
}
