/**
 * PO Processor - Background Service Worker
 * Simplified version - popup now makes direct API calls
 */

const API_BASE = 'http://127.0.0.1:8001';

// Keep service worker alive
chrome.runtime.onInstalled.addListener(() => {
    console.log('[PO Processor] Extension installed');
});

// Listen for messages (still needed for content script communication)
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    console.log('[Background] Received:', request.action);
    
    if (request.action === 'apiCall') {
        handleApiCall(request.data)
            .then(data => {
                console.log('[Background] Success');
                sendResponse({ success: true, data });
            })
            .catch(error => {
                console.error('[Background] Error:', error);
                sendResponse({ success: false, error: error.message });
            });
        return true; // Keep channel open
    }
    
    return true;
});

async function handleApiCall({ endpoint, method = 'GET', body = null }) {
    const url = `${API_BASE}${endpoint}`;

    const options = {
        method,
        headers: {}
    };

    if (body && method !== 'GET') {
        if (endpoint === '/process-complete') {
            const formData = new URLSearchParams();
            for (const [key, value] of Object.entries(body)) {
                formData.append(key, value || '');
            }
            options.headers['Content-Type'] = 'application/x-www-form-urlencoded';
            options.body = formData.toString();
        } else {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
    }

    const response = await fetch(url, options);

    if (!response.ok) {
        throw new Error(`Server error: ${response.status}`);
    }

    return response.json();
}

console.log('[PO Processor] Background service worker loaded');
