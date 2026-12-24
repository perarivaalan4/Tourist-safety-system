/* ============================================================
   Smart Tourist Safety System — Main JS
   ============================================================ */

// ── Sidebar Toggle ──────────────────────────────────────────
const sidebar = document.getElementById('sidebar');
const mainContent = document.getElementById('main-content');
const mobileToggle = document.getElementById('sidebarToggle');
const sidebarBackdrop = document.getElementById('sidebarBackdrop');

if (sidebar && mainContent && mobileToggle) {
  const setExpanded = (expanded, mobile) => {
    const label = mobile
      ? (expanded ? 'Close navigation' : 'Open navigation')
      : (expanded ? 'Collapse navigation' : 'Expand navigation');
    mobileToggle.setAttribute('aria-expanded', String(expanded));
    mobileToggle.setAttribute('aria-label', label);
    mobileToggle.title = label;
    const buttonLabel = mobileToggle.querySelector('.sidebar-toggle-label');
    if (buttonLabel) {
      buttonLabel.textContent = mobile
        ? (expanded ? 'Close' : 'Menu')
        : (expanded ? 'Collapse' : 'Expand');
    }
    const icon = mobileToggle.querySelector('i');
    if (icon) {
      const iconName = mobile
        ? (expanded ? 'bi-x-lg' : 'bi-list')
        : (expanded ? 'bi-chevron-left' : 'bi-chevron-right');
      icon.className = `bi ${iconName} fs-5`;
    }
  };
  const closeMobileSidebar = () => {
    sidebar.classList.remove('show');
    if (sidebarBackdrop) sidebarBackdrop.classList.remove('show');
    setExpanded(false, true);
  };

  const toggleMobileSidebar = () => {
    const expanded = !sidebar.classList.contains('show');
    sidebar.classList.toggle('show', expanded);
    if (sidebarBackdrop) sidebarBackdrop.classList.toggle('show', expanded);
    setExpanded(expanded, true);
  };
  const toggleDesktopSidebar = () => {
    const expanded = sidebar.classList.contains('closed');
    sidebar.classList.toggle('closed', !expanded);
    mainContent.classList.toggle('sidebar-hidden', !expanded);
    setExpanded(expanded, false);
  };

  if (mobileToggle) {
    mobileToggle.addEventListener('click', () => {
      if (window.innerWidth <= 991) toggleMobileSidebar();
      else toggleDesktopSidebar();
    });
  }
  if (sidebarBackdrop) sidebarBackdrop.addEventListener('click', closeMobileSidebar);
  document.addEventListener('click', event => {
    if (window.innerWidth <= 991 && sidebar.classList.contains('show')
        && !sidebar.contains(event.target)
        && (!mobileToggle || !mobileToggle.contains(event.target))) {
      closeMobileSidebar();
    }
  });
  setExpanded(window.innerWidth > 991, window.innerWidth <= 991);
  window.addEventListener('resize', () => {
    sidebar.classList.remove('show', 'closed');
    mainContent.classList.remove('sidebar-hidden');
    if (sidebarBackdrop) sidebarBackdrop.classList.remove('show');
    setExpanded(window.innerWidth > 991, window.innerWidth <= 991);
  });
}

// ── Live Location Tracking ──────────────────────────────────
let locationInterval = null;

function startLocationTracking() {
  if (document.body.dataset.locationSharing !== 'enabled' || !navigator.geolocation) return;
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
  locationInterval = setInterval(sendLocation, 30000); // every 30s
}

function showGeoFenceWarning(warnings) {
  const modalElement = document.getElementById('geoFenceModal');
  const modal = bootstrap.Modal.getOrCreateInstance(modalElement);
  const details = document.getElementById('geoFenceDetails');
  details.replaceChildren();
  warnings.forEach(w => {
    const cls = w.risk === 'high' ? 'danger' : w.risk === 'medium' ? 'warning' : 'info';
    const item = document.createElement('div'); item.className = `alert alert-${cls} mb-2`;
    const name = document.createElement('strong'); name.textContent = w.name || 'Danger zone';
    const description = document.createElement('small'); description.textContent = w.description || '';
    const risk = document.createElement('span'); risk.className = `badge bg-${cls}`; risk.textContent = `${String(w.risk || 'unknown').toUpperCase()} RISK`;
    item.append(name, document.createElement('br'), description, document.createElement('br'), risk);
    details.appendChild(item);
  });
  modal.show();
}

// ── Quick SOS ───────────────────────────────────────────────
function quickSOS() {
  if (!confirm('Send an SOS alert to SAFORA administrators? Location is included only when sharing is enabled and your browser provides it.')) return;
  const sendSOS = (lat, lng) => {
    fetch('/sos/quick', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lat, lng })
    })
    .then(async r => { const data = await r.json().catch(() => ({})); if (!r.ok) throw new Error(data.message || 'SOS could not be sent.'); return data; })
    .then(data => { if (data.status === 'ok') showToast('SOS alert submitted. Contact local emergency services if you need immediate help.', 'danger'); })
    .catch(error => showToast(error.message || 'SOS could not be sent. Please retry or call emergency services.', 'warning'));
  };
  if (document.body.dataset.locationSharing !== 'enabled') {
    sendSOS(null, null);
  } else if (navigator.geolocation) {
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
  const icon = document.createElement('i'); icon.className = `bi bi-${icons[type] || 'info-circle-fill'}`;
  const text = document.createElement('span'); text.textContent = String(message);
  toast.append(icon, text);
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
  if (document.body.dataset.locationSharing !== 'enabled' || !navigator.geolocation) return;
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

window.loadGooglePlaceReviews = async function(placeId, panel, button) {
  if (!placeId) {
    panel.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    panel.textContent = 'Google reviews are unavailable for this place.';
    return;
  }
  if (panel.dataset.loaded === 'true') {
    panel.hidden = !panel.hidden;
    button.textContent = panel.hidden ? 'Show Google reviews' : 'Hide Google reviews';
    button.setAttribute('aria-expanded', String(!panel.hidden));
    return;
  }

  button.disabled = true;
  panel.hidden = false;
  button.setAttribute('aria-expanded', 'true');
  panel.textContent = 'Loading Google reviews…';
  try {
    const response = await fetch(`/api/google-place-reviews?place_id=${encodeURIComponent(placeId)}`, {
      credentials: 'same-origin',
      headers: {'Accept': 'application/json'}
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `Google Places returned HTTP ${response.status}`);

    panel.replaceChildren();
    const ratingValue = Number(data.rating);
    const ratingCount = data.user_rating_count == null ? NaN : Number(data.user_rating_count);
    const summary = document.createElement('div');
    summary.className = 'small fw-semibold text-warning mb-2';
    summary.textContent = Number.isFinite(ratingValue) && ratingValue > 0
      ? `Google rating: ${ratingValue.toFixed(1)}/5${Number.isFinite(ratingCount) ? ` · ${ratingCount.toLocaleString()} reviews` : ''}`
      : 'Google rating unavailable';
    panel.appendChild(summary);

    const source = document.createElement('div');
    source.className = 'small text-muted mb-2';
    source.append('Reviews from ');
    const mapsLink = document.createElement('a');
    mapsLink.href = `https://www.google.com/maps/search/?api=1&query=place_id:${encodeURIComponent(placeId)}`;
    mapsLink.target = '_blank';
    mapsLink.rel = 'noopener noreferrer';
    mapsLink.textContent = 'Google Maps';
    source.appendChild(mapsLink);
    panel.appendChild(source);

    if (!Array.isArray(data.reviews) || !data.reviews.length) {
      const empty = document.createElement('p');
      empty.className = 'small text-muted mb-0';
      empty.textContent = 'No Google reviews are available for this place.';
      panel.appendChild(empty);
    } else {
      data.reviews.forEach(review => {
        const item = document.createElement('article');
        item.className = 'border rounded p-2 mb-2';
        const authorLine = document.createElement('div');
        authorLine.className = 'd-flex justify-content-between align-items-start gap-2';
        const author = document.createElement('span');
        author.className = 'small fw-semibold';
        const authorUri = typeof review.author_uri === 'string' && /^https?:\/\//i.test(review.author_uri);
        if (review.author_name && authorUri) {
          const authorLink = document.createElement('a');
          authorLink.href = review.author_uri;
          authorLink.target = '_blank';
          authorLink.rel = 'noopener noreferrer';
          authorLink.textContent = review.author_name;
          author.appendChild(authorLink);
        } else {
          author.textContent = review.author_name || 'Google Maps user';
        }
        authorLine.appendChild(author);

        const rating = Number(review.rating);
        const ratingText = document.createElement('span');
        ratingText.className = 'small text-warning text-nowrap';
        ratingText.textContent = Number.isFinite(rating) && rating > 0 ? `★ ${rating}/5` : '';
        authorLine.appendChild(ratingText);
        item.appendChild(authorLine);

        if (review.relative_publish_time) {
          const published = document.createElement('div');
          published.className = 'small text-muted';
          published.textContent = review.relative_publish_time;
          item.appendChild(published);
        }
        const text = document.createElement('p');
        text.className = 'small mb-1 mt-1';
        text.textContent = review.text || 'No written comment.';
        item.appendChild(text);

        if (typeof review.google_maps_uri === 'string' && /^https?:\/\//i.test(review.google_maps_uri)) {
          const reviewLink = document.createElement('a');
          reviewLink.className = 'small';
          reviewLink.href = review.google_maps_uri;
          reviewLink.target = '_blank';
          reviewLink.rel = 'noopener noreferrer';
          reviewLink.textContent = 'View review on Google Maps';
          item.appendChild(reviewLink);
        }
        panel.appendChild(item);
      });
    }

    panel.dataset.loaded = 'true';
    button.textContent = 'Hide Google reviews';
  } catch (error) {
    panel.textContent = error.message || 'Google reviews could not be loaded. Please retry.';
    button.textContent = 'Retry Google reviews';
  } finally {
    button.disabled = false;
  }
};
