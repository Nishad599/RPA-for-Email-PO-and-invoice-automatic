/**
 * PO Processor - Gmail Content Script
 * Injects Process PO button and extracts email content
 */

const API_BASE = 'http://127.0.0.1:8001';

// =========================================
// Email Extraction
// =========================================

function extractCurrentEmail() {
    try {
        // Subject - try multiple selectors
        const subjectEl = document.querySelector('h2[data-thread-perm-id]') ||
            document.querySelector('.hP') ||
            document.querySelector('[role="heading"][data-thread-perm-id]') ||
            document.querySelector('.ha h2');
        const subject = subjectEl?.textContent?.trim() || '';

        // Sender - try multiple selectors
        const senderEl = document.querySelector('.gD[email]') ||
            document.querySelector('[email]') ||
            document.querySelector('.go');
        const sender = senderEl?.getAttribute('email') ||
            senderEl?.textContent?.trim() || '';

        // Body - try multiple selectors
        const bodyEl = document.querySelector('.a3s.aiL') ||
            document.querySelector('.ii.gt div') ||
            document.querySelector('[data-message-id] .a3s');
        const body = bodyEl?.innerText?.trim() || '';

        // Date
        const dateEl = document.querySelector('.g3') ||
            document.querySelector('.gH .gK .g3');
        const date = dateEl?.textContent?.trim() || dateEl?.getAttribute('title') || '';

        console.log('[PO Processor] Extracted:', { subject, sender, bodyLength: body.length });

        return { subject, sender, body, date };
    } catch (e) {
        console.error('[PO Processor] Extract error:', e);
        return null;
    }
}

// =========================================
// Button Creation
// =========================================

function createProcessButton() {
    const btn = document.createElement('button');
    btn.id = 'po-process-btn';
    btn.innerHTML = '<span style="margin-right:6px">⚡</span> Process PO';
    btn.style.cssText = `
        background: linear-gradient(135deg, #4f46e5, #7c3aed);
        color: white;
        border: none;
        border-radius: 4px;
        padding: 8px 16px;
        font-size: 14px;
        font-weight: 500;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        margin-left: 8px;
        transition: all 0.2s ease;
        box-shadow: 0 2px 4px rgba(79, 70, 229, 0.3);
        font-family: 'Google Sans', Roboto, sans-serif;
    `;

    btn.onmouseenter = () => {
        btn.style.transform = 'translateY(-1px)';
        btn.style.boxShadow = '0 4px 8px rgba(79, 70, 229, 0.4)';
    };
    btn.onmouseleave = () => {
        btn.style.transform = 'translateY(0)';
        btn.style.boxShadow = '0 2px 4px rgba(79, 70, 229, 0.3)';
    };

    btn.onclick = handleProcessClick;
    return btn;
}

function injectButton() {
    if (document.getElementById('po-process-btn')) return;

    // Find toolbar - try multiple selectors
    const toolbar = document.querySelector('.ade') ||
        document.querySelector('.G-atb') ||
        document.querySelector('[gh="mtb"]') ||
        document.querySelector('.iH > div');

    if (toolbar && !toolbar.querySelector('#po-process-btn')) {
        const btn = createProcessButton();
        toolbar.appendChild(btn);
        console.log('[PO Processor] Button injected');
    }
}

// =========================================
// Processing
// =========================================

async function handleProcessClick() {
    const btn = document.getElementById('po-process-btn');
    if (!btn) return;

    console.log('[PO Processor] Process button clicked');
    const originalHTML = btn.innerHTML;

    try {
        btn.innerHTML = '<span class="po-spinner"></span> Processing...';
        btn.disabled = true;
        btn.style.opacity = '0.7';

        const emailData = extractCurrentEmail();
        if (!emailData || !emailData.body) {
            console.error('[PO Processor] Extraction failed - no body found');
            throw new Error('Could not extract email content. Please ensure an email is fully loaded and open.');
        }

        console.log('[PO Processor] Sending request to backend...');

        // Send to background script
        chrome.runtime.sendMessage({
            action: 'apiCall',
            data: {
                endpoint: '/process-complete',
                method: 'POST',
                body: {
                    email_subject: emailData.subject,
                    email_sender: emailData.sender,
                    email_body: emailData.body,
                    email_date: emailData.date,
                    auto_reply: 'false' // Keep false by default for safety in Gmail UI
                }
            }
        }, (response) => {
            console.log('[PO Processor] Response received:', response);

            btn.innerHTML = originalHTML;
            btn.disabled = false;
            btn.style.opacity = '1';

            if (chrome.runtime.lastError) {
                console.error('[PO Processor] Runtime error:', chrome.runtime.lastError);
                showNotification('error', { message: 'Extension communication error. Please refresh the page.' });
                return;
            }

            if (response && response.success) {
                console.log('[PO Processor] Successfully processed');
                showNotification('success', response.data);
            } else {
                console.error('[PO Processor] Server error:', response?.error);
                showNotification('error', {
                    message: response?.error || 'Server error. Ensure api_server_v3.py is running on port 8001.'
                });
            }
        });

    } catch (error) {
        console.error('[PO Processor] Error:', error);
        btn.innerHTML = originalHTML;
        btn.disabled = false;
        btn.style.opacity = '1';
        showNotification('error', { message: error.message });
    }
}

// =========================================
// Notifications
// =========================================

function showNotification(type, data) {
    const existing = document.getElementById('po-notification');
    if (existing) existing.remove();

    const notification = document.createElement('div');
    notification.id = 'po-notification';

    if (type === 'success') {
        const hasInvoice = data.invoice?.generated;
        const availableCount = data.inventory?.available?.length || 0;

        notification.innerHTML = `
            <div style="display:flex;align-items:flex-start;gap:12px">
                <span style="font-size:24px">${hasInvoice ? '✅' : '⚠️'}</span>
                <div>
                    <strong style="font-size:14px">PO Processed${hasInvoice ? ' - Invoice Ready' : ''}</strong>
                    <p style="margin:4px 0 0;font-size:12px;opacity:0.9">
                        Customer: ${data.po_data?.customer_name || 'Unknown'}<br>
                        PO: ${data.po_data?.po_number || 'N/A'}<br>
                        Items: ${availableCount} available
                    </p>
                    ${hasInvoice ? `
                        <a href="${API_BASE}${data.invoice.download_url}" 
                           target="_blank"
                           style="display:inline-block;margin-top:8px;color:#818cf8;font-size:12px;text-decoration:none">
                            📄 Download Invoice
                        </a>
                    ` : ''}
                </div>
                <button onclick="this.parentElement.parentElement.remove()" 
                        style="background:none;border:none;color:white;cursor:pointer;font-size:18px;margin-left:auto">×</button>
            </div>
        `;
        notification.style.cssText = `
            position: fixed;
            bottom: 20px;
            right: 20px;
            background: #1e293b;
            color: white;
            padding: 16px 20px;
            border-radius: 12px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.3);
            z-index: 99999;
            max-width: 320px;
            animation: poSlideIn 0.3s ease;
            font-family: 'Segoe UI', sans-serif;
        `;
    } else {
        notification.innerHTML = `
            <div style="display:flex;align-items:center;gap:12px">
                <span style="font-size:24px">❌</span>
                <div style="flex:1">
                    <strong style="font-size:14px">Processing Failed</strong>
                    <p style="margin:4px 0 0;font-size:12px;opacity:0.9">${data.message}</p>
                </div>
                <button onclick="this.parentElement.parentElement.remove()" 
                        style="background:none;border:none;color:white;cursor:pointer;font-size:18px">×</button>
            </div>
        `;
        notification.style.cssText = `
            position: fixed;
            bottom: 20px;
            right: 20px;
            background: #7f1d1d;
            color: white;
            padding: 16px 20px;
            border-radius: 12px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.3);
            z-index: 99999;
            max-width: 320px;
            animation: poSlideIn 0.3s ease;
            font-family: 'Segoe UI', sans-serif;
        `;
    }

    document.body.appendChild(notification);

    // Auto dismiss
    setTimeout(() => {
        if (notification.parentElement) {
            notification.style.animation = 'poSlideOut 0.3s ease forwards';
            setTimeout(() => notification.remove(), 300);
        }
    }, 10000);
}

// =========================================
// Initialize
// =========================================

// Add styles
const style = document.createElement('style');
style.textContent = `
    @keyframes poSlideIn {
        from { transform: translateX(100%); opacity: 0; }
        to { transform: translateX(0); opacity: 1; }
    }
    @keyframes poSlideOut {
        from { transform: translateX(0); opacity: 1; }
        to { transform: translateX(100%); opacity: 0; }
    }
    .po-spinner {
        display: inline-block;
        width: 14px;
        height: 14px;
        border: 2px solid rgba(255,255,255,0.3);
        border-top-color: white;
        border-radius: 50%;
        animation: poSpin 0.8s linear infinite;
        margin-right: 6px;
    }
    @keyframes poSpin {
        to { transform: rotate(360deg); }
    }
`;
document.head.appendChild(style);

// Watch for Gmail navigation
const observer = new MutationObserver(() => {
    if (document.querySelector('.a3s.aiL') || document.querySelector('.ii.gt')) {
        setTimeout(injectButton, 500);
    }
});

observer.observe(document.body, { childList: true, subtree: true });

// Initial injection
setTimeout(injectButton, 2000);

// Listen for popup requests
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request.action === 'getEmailData') {
        const data = extractCurrentEmail();
        sendResponse({ success: !!data?.body, data });
    }
    return true;
});

console.log('[PO Processor] Content script loaded v2.0');
