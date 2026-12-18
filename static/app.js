/* LocalMatch — plain JavaScript, no framework/build tools needed. */
(() => {
  const rolePicker = document.getElementById('role-picker');
  const companyField = document.getElementById('company-field');
  if (rolePicker && companyField) {
    const syncRole = () => {
      const show = rolePicker.value === 'employer';
      companyField.classList.toggle('hidden', !show);
      companyField.querySelector('input').required = show;
    };
    rolePicker.addEventListener('change', syncRole);
    syncRole();
  }

  const searchForm = document.getElementById('search-form');
  if (!searchForm) return;

  const jobGrid = document.getElementById('job-grid');
  const summary = document.getElementById('results-summary');
  const empty = document.getElementById('results-empty');
  const placeInput = document.getElementById('search-place');
  const feedback = document.getElementById('location-feedback');
  const locationButton = document.getElementById('use-location');
  const submitButton = document.getElementById('search-submit');
  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[ch]);
  let position = null;
  let gpsActive = false;
  let requestCounter = 0;

  function setFeedback(message, isError = false) {
    feedback.textContent = message;
    feedback.classList.toggle('feedback-error', isError);
  }

  function jobCard(job) {
    const skills = job.required_skills.slice(0, 3).map(s =>
      `<span class="skill-tag">${escapeHtml(s)}</span>`).join('');
    const match = job.match === null ? '' : `<span class="match-pill">✦ ${job.match}% skill match</span>`;
    const distance = job.distance_km === null ? '' : `<span>⌖ ${job.distance_km.toFixed(1)} km away</span>`;
    const companyInitial = escapeHtml(job.company.slice(0, 1).toUpperCase());
    return `<article class="job-card">
      <div class="job-card-head"><span class="job-icon">${companyInitial}</span><span class="job-type">${escapeHtml(job.job_type)}</span></div>
      <h4><a href="${escapeHtml(job.url)}">${escapeHtml(job.title)}</a></h4>
      <p class="job-company">${escapeHtml(job.company)}</p>
      <div class="job-meta"><span>⌖ ${escapeHtml(job.city)}</span><span>◷ ${escapeHtml(job.work_mode)}</span>${distance}</div>
      <div class="job-skills">${skills || '<span class="skill-tag">All skill levels</span>'}</div>
      <div class="card-divider"></div>
      <div class="job-card-foot"><div><span class="salary-label">MONTHLY SALARY</span><strong class="job-salary">${escapeHtml(job.salary_display)}</strong></div><a class="circle-arrow" href="${escapeHtml(job.url)}" aria-label="View ${escapeHtml(job.title)}">↗</a></div>
      ${match ? `<div class="match-row-foot">${match}</div>` : ''}
    </article>`;
  }

  async function loadJobs() {
    const ticket = ++requestCounter;
    const params = new URLSearchParams();
    const keys = {q: 'search-keyword', job_type: 'filter-type', max_distance: 'filter-distance',
      min_salary: 'filter-salary', skills: 'filter-skills', sort: 'filter-sort'};
    Object.entries(keys).forEach(([key, id]) => {
      const value = document.getElementById(id).value.trim();
      if (value) params.set(key, value);
    });
    if (position) {
      params.set('lat', position.lat.toString());
      params.set('lon', position.lon.toString());
    }
    jobGrid.innerHTML = '<div class="loading-placeholder">Finding your next opportunity…</div>';
    empty.classList.add('hidden');
    summary.textContent = 'Searching opportunities…';
    try {
      const response = await fetch(`/api/jobs?${params.toString()}`, {headers: {'Accept': 'application/json'}});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Search failed');
      if (ticket !== requestCounter) return;
      summary.textContent = `${data.count} ${data.count === 1 ? 'opportunity' : 'opportunities'} found${position ? ' near your selected location' : ''}`;
      jobGrid.innerHTML = data.jobs.map(jobCard).join('');
      if (!data.jobs.length) empty.classList.remove('hidden');
    } catch (error) {
      if (ticket !== requestCounter) return;
      jobGrid.innerHTML = '';
      summary.textContent = 'Unable to load jobs';
      setFeedback(error.message || 'Please try again.', true);
    }
  }

  searchForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    submitButton.disabled = true;
    const place = placeInput.value.trim();
    try {
      if (place && !gpsActive) {
        setFeedback('Looking up your location…');
        const response = await fetch(`/api/geocode?place=${encodeURIComponent(place)}`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Location lookup failed.');
        position = {lat: data.latitude, lon: data.longitude};
        setFeedback(`⌖ Searching around ${data.display_name}`);
      } else if (!place) {
        position = null;
        gpsActive = false;
        setFeedback('');
      }
      if (document.getElementById('filter-distance').value && !position) {
        throw new Error('Choose a town or use GPS before filtering by distance.');
      }
      await loadJobs();
    } catch (error) {
      setFeedback(error.message || 'Location lookup failed.', true);
      // Avoid showing geographically incorrect search results.
      jobGrid.innerHTML = '';
      summary.textContent = 'Please correct the location and search again.';
      empty.classList.add('hidden');
    } finally {
      submitButton.disabled = false;
    }
  });

  placeInput.addEventListener('input', () => {
    gpsActive = false;
    position = null;
    setFeedback('');
  });

  locationButton.addEventListener('click', () => {
    if (!navigator.geolocation) {
      setFeedback('Your browser does not support GPS. Try entering your town instead.', true);
      return;
    }
    locationButton.disabled = true;
    setFeedback('Requesting location permission…');
    navigator.geolocation.getCurrentPosition(async ({coords}) => {
      position = {lat: coords.latitude, lon: coords.longitude};
      gpsActive = true;
      placeInput.value = 'Current location (GPS)';
      setFeedback(`✓ GPS location selected (accuracy ~${Math.round(coords.accuracy)} m)`);
      locationButton.disabled = false;
      await loadJobs();
    }, error => {
      locationButton.disabled = false;
      setFeedback('Location not available or permission denied. Enter a town or PIN code instead.', true);
    }, {timeout: 12000, enableHighAccuracy: false});
  });

  function resetFilters() {
    searchForm.reset();
    position = null;
    gpsActive = false;
    setFeedback('');
    loadJobs();
  }
  document.getElementById('reset-filters').addEventListener('click', resetFilters);
  document.getElementById('empty-reset').addEventListener('click', resetFilters);
  loadJobs();
})();
