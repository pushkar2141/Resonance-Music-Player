/**
 * Resonance — REST API Client & Direct Cloud / Local Upload Controller
 */

export async function apiRequest(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = localStorage.getItem('resonance_token');
  if (token && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...options,
    headers,
  });
  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const msg = data && typeof data === 'object' && data.error ? data.error : `Request failed (${response.status})`;
    const err = new Error(msg);
    err.status = response.status;
    err.data = data;
    throw err;
  }
  return data;
}

export async function login(email, password) {
  const res = await apiRequest('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
  if (res.token) {
    localStorage.setItem('resonance_token', res.token);
  }
  return res;
}

export async function register(email, password, displayName) {
  const res = await apiRequest('/api/auth/register', {
    method: 'POST',
    body: JSON.stringify({ email, password, display_name: displayName }),
  });
  if (res.token) {
    localStorage.setItem('resonance_token', res.token);
  }
  return res;
}

export async function loginDemo() {
  const res = await apiRequest('/api/auth/demo', {
    method: 'POST',
  });
  if (res.token) {
    localStorage.setItem('resonance_token', res.token);
  }
  return res;
}

export async function logout() {
  try {
    await apiRequest('/api/auth/logout', { method: 'POST' });
  } finally {
    localStorage.removeItem('resonance_token');
  }
}

export async function getMe() {
  return await apiRequest('/api/auth/me', { method: 'GET' });
}

/**
 * Extract audio duration locally in browser via blob URL without server processing.
 */
function getClientAudioDuration(file) {
  return new Promise((resolve) => {
    try {
      const url = URL.createObjectURL(file);
      const audio = new Audio();
      audio.preload = 'metadata';
      const cleanup = () => {
        try { URL.revokeObjectURL(url); } catch (_e) {}
      };
      audio.onloadedmetadata = () => {
        const dur = audio.duration;
        cleanup();
        resolve(Number.isFinite(dur) && dur > 0 ? dur : 0.0);
      };
      audio.onerror = () => {
        cleanup();
        resolve(0.0);
      };
      audio.src = url;
      // Safety timeout after 2 seconds
      setTimeout(() => { cleanup(); resolve(0.0); }, 2000);
    } catch (_e) {
      resolve(0.0);
    }
  });
}

/**
 * Upload an audio file with progress tracking and direct-to-cloud support.
 * For Supabase Storage:
 * 1. Requests a short-lived signed upload URL from Flask backend (/api/songs/upload/authorize).
 * 2. Streams binary data directly to Supabase Storage using HTTP PUT (0% - 100% progress).
 * 3. Notifies Flask backend to index metadata and generate artwork (/api/songs/upload/complete).
 *
 * For local offline development without Supabase:
 * Falls back transparently to traditional multipart upload (/api/songs/upload).
 */
export async function uploadFileWithProgress(file, onProgress, onCancelRef) {
  // Step 1: Request authorization from backend (tiny JSON, bypasses Vercel 4.5MB limit)
  let authData;
  try {
    authData = await apiRequest('/api/songs/upload/authorize', {
      method: 'POST',
      body: JSON.stringify({
        filename: file.name,
        file_size: file.size,
        mime_type: file.type || 'audio/mpeg',
      }),
    });
  } catch (err) {
    throw err;
  }

  // Pre-calculate audio duration in parallel
  const durationPromise = getClientAudioDuration(file);

  // Step 2: Perform direct upload depending on provider
  if (authData.provider === 'supabase' && authData.signed_url) {
    await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      if (onCancelRef && typeof onCancelRef === 'object') {
        onCancelRef.abort = () => xhr.abort();
      }

      xhr.open(authData.method || 'PUT', authData.signed_url, true);

      // Set headers provided by backend (e.g. Content-Type)
      if (authData.headers) {
        Object.entries(authData.headers).forEach(([k, v]) => {
          xhr.setRequestHeader(k, v);
        });
      }

      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable && typeof onProgress === 'function') {
          const pct = Math.min(99, Math.round((evt.loaded / evt.total) * 100));
          onProgress(pct);
        }
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          if (typeof onProgress === 'function') onProgress(100);
          resolve();
        } else {
          let errDetail = '';
          try {
            const parsed = JSON.parse(xhr.responseText || '{}');
            errDetail = parsed.message || parsed.error || '';
          } catch (_e) {}
          const err = new Error(errDetail || `Cloud upload failed (${xhr.status})`);
          err.status = xhr.status;
          reject(err);
        }
      };

      xhr.onerror = () => reject(new Error('Network error uploading to cloud storage.'));
      xhr.onabort = () => reject(new Error('Upload cancelled.'));

      // Send raw binary file to Supabase Storage signed URL
      xhr.send(file);
    });

    // Step 3: Complete registration and index metadata on backend
    const duration = await durationPromise;
    const completeRes = await apiRequest('/api/songs/upload/complete', {
      method: 'POST',
      body: JSON.stringify({
        storage_path: authData.storage_path,
        filename: file.name,
        file_size: file.size,
        mime_type: file.type || 'audio/mpeg',
        duration: duration,
      }),
    });

    return completeRes;
  }

  // Fallback: Traditional local upload
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    if (onCancelRef && typeof onCancelRef === 'object') {
      onCancelRef.abort = () => xhr.abort();
    }
    const formData = new FormData();
    formData.append('files', file);

    xhr.open('POST', authData.upload_url || '/api/songs/upload', true);

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && typeof onProgress === 'function') {
        const pct = Math.round((evt.loaded / evt.total) * 100);
        onProgress(pct);
      }
    };

    xhr.onload = () => {
      let json = {};
      try {
        json = JSON.parse(xhr.responseText || '{}');
      } catch (_e) {}
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(json);
      } else {
        const err = new Error(json.error || `Upload failed (${xhr.status})`);
        err.status = xhr.status;
        err.data = json;
        reject(err);
      }
    };

    xhr.onerror = () => reject(new Error('Network error during file upload.'));
    xhr.onabort = () => reject(new Error('Upload cancelled.'));
    xhr.send(formData);
  });
}
