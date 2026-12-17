/* ============================================================
   Smart Tourist Safety System — Main JS
   ============================================================ */

// Add the CSRF token to same-origin unsafe fetch requests.
const originalFetch = window.fetch.bind(window);
window.fetch = (resource, options = {}) => {
  const method = (options.method || 'GET').toUpperCase();
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    const url = typeof resource === 'string' ? resource : resource.url;
    const sameOrigin = url.startsWith('/') || url.startsWith(window.location.origin);
    if (sameOrigin) {
      const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
      if (csrfToken) {
        const headers = new Headers(options.headers || {});
        headers.set('X-CSRFToken', csrfToken);
        options = { ...options, headers };
      }
    }
  }
  return originalFetch(resource, options);
};

// ── Sidebar Toggle ──────────────────────────────────────────
const sidebar = document.getElementById('sidebar');
const mainContent = document.getElementById('main-content');
const toggleBtn = document.getElementById('sidebarToggle');

if (toggleBtn) {
  toggleBtn.addEventListener('click', () => {
    const isMobile = window.innerWidth <= 768;
    if (isMobile) {
      sidebar.classList.toggle('mobile-open');
    } else {
      sidebar.classList.toggle('collapsed');
      mainContent.classList.toggle('expanded');
    }
  });
}

// Close sidebar on mobile click-outside
document.addEventListener('click', (e) => {
  if (window.innerWidth <= 768 && sidebar && sidebar.classList.contains('mobile-open')) {
    if (!sidebar.contains(e.target) && !toggleBtn.contains(e.target)) {
      sidebar.classList.remove('mobile-open');
    }
  }
});

// ── Live Location Tracking ──────────────────────────────────
function startLocationTracking() {
  if (!navigator.geolocation) return;
  const sendLocation = () => {
    navigator.geolocation.getCurrentPosition(pos => {
      fetch('/location/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          accuracy: pos.coords.accuracy
        })
      })
      .then(r => r.json())
      .then(data => {
        if (data.warnings && data.warnings.length > 0) {
          showGeoFenceWarning(data.warnings);
        }
      })
      .catch(() => {});
    }, () => {}, { enableHighAccuracy: true });
  };
  sendLocation();
  setInterval(sendLocation, 30000); // every 30s
}

function showGeoFenceWarning(warnings) {
  const modal = new bootstrap.Modal(document.getElementById('geoFenceModal'));
  const details = document.getElementById('geoFenceDetails');
  let html = '';
  warnings.forEach(w => {
    const cls = w.risk === 'high' ? 'danger' : w.risk === 'medium' ? 'warning' : 'info';
    html += `<div class="alert alert-${cls} mb-2">
      <strong>${w.name}</strong><br>
      <small>${w.description || ''}</small><br>
      <span class="badge bg-${cls}">${w.risk.toUpperCase()} RISK</span>
    </div>`;
  });
  details.innerHTML = html;
  modal.show();
}

// ── Quick SOS ───────────────────────────────────────────────
function quickSOS() {
  if (!confirm('🆘 Send SOS Emergency Alert?\n\nThis will alert all admins with your current location.')) return;
  const sendSOS = (lat, lng) => {
    fetch('/sos/quick', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lat, lng })
    })
    .then(r => r.json())
    .then(data => {
      if (data.status === 'ok') {
        showToast('🆘 SOS Alert Sent! Help is on the way.', 'danger');
      }
    });
  };
  if (navigator.geolocation) {
    navigator.geolocation.getCurrentPosition(
      pos => sendSOS(pos.coords.latitude, pos.coords.longitude),
      () => sendSOS(null, null)
    );
  } else {
    sendSOS(null, null);
  }
}

// ── Toast Notifications ──────────────────────────────────────
function showToast(message, type = 'success') {
  const container = document.getElementById('toastContainer') || (() => {
    const c = document.createElement('div');
    c.id = 'toastContainer';
    c.style.cssText = 'position:fixed;top:80px;right:20px;z-index:9999;display:flex;flex-direction:column;gap:8px;';
    document.body.appendChild(c);
    return c;
  })();
  const toast = document.createElement('div');
  toast.className = `alert alert-${type} shadow-lg d-flex align-items-center gap-2 mb-0`;
  toast.style.cssText = 'min-width:280px;max-width:380px;animation:fadeInUp 0.3s ease;';
  const icons = { success: 'check-circle-fill', danger: 'exclamation-triangle-fill', warning: 'exclamation-circle-fill', info: 'info-circle-fill' };
  toast.innerHTML = `<i class="bi bi-${icons[type] || 'info-circle-fill'}"></i><span>${message}</span>`;
  container.appendChild(toast);
  setTimeout(() => { toast.style.opacity = '0'; toast.style.transition = 'opacity 0.4s'; setTimeout(() => toast.remove(), 400); }, 4000);
}

// ── Favourite toggle ─────────────────────────────────────────
function toggleFav(placeId, btn) {
  fetch(`/favourite/${placeId}`, { method: 'POST', headers: { 'X-Requested-With': 'XMLHttpRequest' } })
    .then(r => r.json())
    .then(data => {
      const icon = btn.querySelector('i');
      if (data.status === 'added') {
        icon.className = 'bi bi-heart-fill text-danger';
        showToast('Added to favourites!', 'success');
      } else {
        icon.className = 'bi bi-heart';
        showToast('Removed from favourites.', 'info');
      }
    });
}

// ── Notification badge refresh ───────────────────────────────
function refreshNotifCount() {
  fetch('/notifications/count')
    .then(r => r.json())
    .then(data => {
      document.querySelectorAll('.notif-badge').forEach(el => {
        el.textContent = data.count;
        el.style.display = data.count > 0 ? '' : 'none';
      });
    })
    .catch(() => {});
}

// ── Auto-fill GPS coords in forms ───────────────────────────
function fillGPS(latId, lngId) {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(pos => {
    const latEl = document.getElementById(latId);
    const lngEl = document.getElementById(lngId);
    if (latEl) latEl.value = pos.coords.latitude.toFixed(6);
    if (lngEl) lngEl.value = pos.coords.longitude.toFixed(6);
    showToast('GPS location captured!', 'success');
  }, () => showToast('Could not get GPS location.', 'warning'));
}

// ── SOS admin resolve ────────────────────────────────────────
function resolveSOSAdmin(id) {
  if (!confirm('Mark this SOS as resolved?')) return;
  fetch(`/admin/sos/${id}/resolve`, { method: 'POST' })
    .then(r => r.json())
    .then(() => {
      const row = document.getElementById(`sos-row-${id}`);
      if (row) {
        row.querySelector('.sos-status').innerHTML = '<span class="badge status-resolved">Resolved</span>';
        row.querySelector('.resolve-btn').remove();
      }
      showToast('SOS resolved!', 'success');
    });
}

// ── Toggle tourist active ────────────────────────────────────
function toggleTouristActive(uid) {
  fetch(`/admin/tourists/${uid}/toggle`, { method: 'POST' })
    .then(r => r.json())
    .then(data => {
      const btn = document.getElementById(`toggle-btn-${uid}`);
      if (btn) {
        btn.innerHTML = data.active
          ? '<i class="bi bi-toggle-on text-success fs-5"></i>'
          : '<i class="bi bi-toggle-off text-secondary fs-5"></i>';
      }
      showToast(data.active ? 'Tourist activated.' : 'Tourist deactivated.', 'info');
    });
}

// ── On page load ─────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  // Start location tracking for tourists
  const isTourist = document.body.dataset.role === 'tourist';
  if (isTourist) {
    startLocationTracking();
    setInterval(refreshNotifCount, 60000);
  }

  // Animate cards
  document.querySelectorAll('.stat-card, .card').forEach((el, i) => {
    el.style.animationDelay = `${i * 0.05}s`;
    el.classList.add('fade-in-up');
  });
});
