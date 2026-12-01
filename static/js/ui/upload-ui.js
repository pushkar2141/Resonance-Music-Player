/**
 * Resonance — Multi-File Drag & Drop Upload Controller with Per-File Progress & Cancellation
 */
import { uploadFileWithProgress } from '../core/api.js';
import { escapeHtml } from '../utils/format.js';
import { showToast } from './toast.js';

export function initUploadUI(onUploadsComplete) {
  const dropzone = document.getElementById('upload-dropzone');
  const fileInput = document.getElementById('file-upload-input');
  const chooseBtn = document.getElementById('btn-choose-files');
  const progressList = document.getElementById('upload-progress-list');

  if (!dropzone || !fileInput) return;

  const triggerPicker = (e) => {
    e.stopPropagation();
    fileInput.click();
  };

  if (chooseBtn) chooseBtn.addEventListener('click', triggerPicker);
  dropzone.addEventListener('click', () => fileInput.click());

  ['dragenter', 'dragover'].forEach((evtName) => {
    dropzone.addEventListener(evtName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropzone.classList.add('is-selected-surface');
    });
  });

  ['dragleave', 'drop'].forEach((evtName) => {
    dropzone.addEventListener(evtName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropzone.classList.remove('is-selected-surface');
    });
  });

  dropzone.addEventListener('drop', (e) => {
    const files = Array.from(e.dataTransfer?.files || []);
    if (files.length) handleFilesBatch(files);
  });

  fileInput.addEventListener('change', () => {
    const files = Array.from(fileInput.files || []);
    if (files.length) handleFilesBatch(files);
    fileInput.value = '';
  });

  async function handleFilesBatch(files) {
    if (!progressList) return;
    let addedCount = 0;

    for (const file of files) {
      const row = document.createElement('div');
      row.className = 'glass-g1';
      row.style.cssText = 'padding:12px 16px; display:flex; flex-direction:column; gap:6px; border-radius:14px; margin-bottom:8px;';
      row.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <span class="text-ui truncate" style="font-weight:600; font-size:13px;">${escapeHtml(file.name)}</span>
          <div style="display:flex; align-items:center; gap:8px;">
            <span class="text-caption tabular-nums" data-status style="font-weight:600;">0%</span>
            <button type="button" class="btn-icon" data-cancel style="width:24px; height:24px; min-width:24px; padding:0; display:inline-flex; align-items:center; justify-content:center; border:none; background:rgba(255,255,255,0.08); border-radius:999px; cursor:pointer;" title="Cancel upload">
              <svg style="width:12px; height:12px;"><use href="#i-x"/></svg>
            </button>
          </div>
        </div>
        <div class="progress-track" style="height:5px; pointer-events:none; border-radius:999px; overflow:hidden;">
          <div class="progress-fill" data-bar style="width:0%; transition:width 0.15s ease;"></div>
        </div>
      `;
      progressList.prepend(row);

      const statusEl = row.querySelector('[data-status]');
      const barEl = row.querySelector('[data-bar]');
      const cancelBtn = row.querySelector('[data-cancel]');

      const cancelRef = { abort: null };
      if (cancelBtn) {
        cancelBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          if (typeof cancelRef.abort === 'function') {
            cancelRef.abort();
          }
        });
      }

      try {
        await uploadFileWithProgress(
          file,
          (pct) => {
            if (statusEl) statusEl.textContent = `${pct}%`;
            if (barEl) barEl.style.width = `${pct}%`;
          },
          cancelRef
        );

        if (statusEl) {
          statusEl.textContent = 'Added';
          statusEl.style.color = 'var(--c-success, #10b981)';
        }
        if (barEl) {
          barEl.style.width = '100%';
          barEl.style.backgroundColor = 'var(--c-success, #10b981)';
        }
        if (cancelBtn) cancelBtn.style.display = 'none';
        addedCount++;
      } catch (err) {
        const isAbort = err.message && err.message.toLowerCase().includes('cancelled');
        if (statusEl) {
          if (isAbort) {
            statusEl.textContent = 'Cancelled';
            statusEl.style.color = '#f59e0b';
          } else if (err.status === 409) {
            statusEl.textContent = 'Duplicate';
            statusEl.style.color = 'var(--c-error, #ef4444)';
          } else {
            statusEl.textContent = 'Rejected';
            statusEl.style.color = 'var(--c-error, #ef4444)';
          }
        }
        if (barEl && !isAbort) {
          barEl.style.backgroundColor = 'var(--c-error, #ef4444)';
        }
        if (cancelBtn) cancelBtn.style.display = 'none';

        if (!isAbort) {
          showToast(err.message || `Failed to upload ${file.name}`, 'error');
        } else {
          showToast(`Upload of ${file.name} was cancelled`, 'info');
        }
      }
    }

    if (addedCount > 0) {
      showToast(`Uploaded ${addedCount} track${addedCount === 1 ? '' : 's'} to Resonance`, 'success');
      if (typeof onUploadsComplete === 'function') {
        await onUploadsComplete();
      }
    }
  }
}
