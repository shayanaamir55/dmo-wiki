// ============================================================
// DIGIMON MASTERS REBORN WIKI - APPLICATION LOGIC
// ============================================================

let pagesIndex = [];
let categories = [];
let fullPagesMap = {};
let imageMap = {};

let currentFilterType = 'all';
let currentCategory = '';
let currentSearchQuery = '';
let currentPage = 1;
const itemsPerPage = 24;

// Global Initialization
document.addEventListener('DOMContentLoaded', async () => {
  console.log('Initializing Digimon Masters Reborn Wiki App...');

  setupEventListeners();
  await loadDatabase();

  renderFeaturedArticles();
  renderCategoriesDropdown();
  renderExplorer();
});

// Load Compiled JSON Datasets
async function loadDatabase() {
  try {
    const [indexRes, catRes, pagesRes, imgMapRes] = await Promise.all([
      fetch('/public/data/pages_index.json'),
      fetch('/public/data/categories.json'),
      fetch('/public/data/full_pages.json'),
      fetch('/public/data/image_map.json'),
    ]);

    pagesIndex = await indexRes.json();
    categories = await catRes.json();
    fullPagesMap = await pagesRes.json();
    imageMap = await imgMapRes.json();

    console.log(`Loaded ${pagesIndex.length} index items and ${Object.keys(imageMap).length} mapped images.`);

    // Update Hero Stats Counters
    document.getElementById('stat-pages').textContent = pagesIndex.length.toLocaleString();
    const digimonCount = pagesIndex.filter(p => p.type === 'digimon').length;
    document.getElementById('stat-digimon').textContent = digimonCount.toLocaleString();

  } catch (err) {
    console.error('Error loading wiki datasets:', err);
  }
}

// Setup Event Listeners
function setupEventListeners() {
  // Navigation Bar Buttons
  document.querySelectorAll('.nav-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      const target = btn.dataset.target;
      if (target === 'home') {
        showSection('section-home');
      } else if (target === 'codex') {
        setFilterType('digimon');
        showSection('section-explorer');
      } else if (target === 'items') {
        setFilterType('item');
        showSection('section-explorer');
      } else if (target === 'maps') {
        setFilterType('map');
        showSection('section-explorer');
      } else if (target === 'all-pages') {
        setFilterType('all');
        showSection('section-explorer');
      }
    });
  });

  // Keyboard shortcut '/' for search
  document.addEventListener('keydown', (e) => {
    if (e.key === '/' && document.activeElement.tagName !== 'INPUT') {
      e.preventDefault();
      document.getElementById('global-search-input').focus();
    } else if (e.key === 'Escape') {
      closeArticleModal();
      document.getElementById('search-dropdown').classList.add('hidden');
    }
  });

  // Global Search Autocomplete
  const searchInput = document.getElementById('global-search-input');
  const searchDropdown = document.getElementById('search-dropdown');

  searchInput.addEventListener('input', (e) => {
    const q = e.target.value.trim().toLowerCase();
    if (q.length < 2) {
      searchDropdown.classList.add('hidden');
      return;
    }

    const matches = pagesIndex
      .filter(p => p.display_title.toLowerCase().includes(q) || p.categories.some(c => c.toLowerCase().includes(q)))
      .slice(0, 8);

    if (matches.length === 0) {
      searchDropdown.innerHTML = '<div class="search-result-item"><span>No Reborn archives found</span></div>';
    } else {
      searchDropdown.innerHTML = matches.map(m => `
        <div class="search-result-item" onclick="openArticle('${escapeQuotes(m.title)}')">
          <span class="search-result-title">${escapeHtml(m.display_title)}</span>
          <span class="search-result-type">${m.type}</span>
        </div>
      `).join('');
    }

    searchDropdown.classList.remove('hidden');
  });

  searchInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      const value = searchInput.value.trim();
      if (value) {
        window.location.href = `/search?search=${encodeURIComponent(value)}`;
      }
    }
  });

  document.addEventListener('click', (e) => {
    if (!searchInput.contains(e.target) && !searchDropdown.contains(e.target)) {
      searchDropdown.classList.add('hidden');
    }
  });

  // Hero Search Input
  document.getElementById('hero-search').addEventListener('keyup', (e) => {
    if (e.key === 'Enter') {
      triggerHeroSearch();
    }
  });

  // Explorer Controls
  document.getElementById('explorer-search').addEventListener('input', (e) => {
    currentSearchQuery = e.target.value.trim().toLowerCase();
    currentPage = 1;
    renderExplorer();
  });

  document.getElementById('explorer-category-select').addEventListener('change', (e) => {
    currentCategory = e.target.value;
    currentPage = 1;
    renderExplorer();
  });

  // Type Filter Tabs
  document.querySelectorAll('.filter-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.filter-tab').forEach(t => t.classList.remove('active'));
      tab.classList.add('active');
      currentFilterType = tab.dataset.type;
      currentPage = 1;
      renderExplorer();
    });
  });
}

// Show Specific Section
function showSection(sectionId) {
  document.querySelectorAll('.page-section').forEach(s => s.classList.remove('active'));
  document.getElementById(sectionId).classList.add('active');
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

// Hero Search Trigger
function triggerHeroSearch() {
  const query = document.getElementById('hero-search').value.trim();
  if (query) {
    currentSearchQuery = query.toLowerCase();
    document.getElementById('explorer-search').value = query;
    showSection('section-explorer');
    renderExplorer();
  }
}

// Quick Category Filter
function filterByCategory(categoryName) {
  currentCategory = categoryName;
  document.getElementById('explorer-category-select').value = categoryName;
  showSection('section-explorer');
  renderExplorer();
}

function setFilterType(type) {
  currentFilterType = type;
  document.querySelectorAll('.filter-tab').forEach(t => {
    t.classList.toggle('active', t.dataset.type === type);
  });
  renderExplorer();
}

// Render Featured Articles on Homepage
function renderFeaturedArticles() {
  const container = document.getElementById('featured-grid');
  if (!container) return;

  // Pick top Digimon / items
  const featured = pagesIndex
    .filter(p => p.type === 'digimon' || p.categories.includes('Digimon') || p.categories.includes('Mercenary Digimon'))
    .slice(0, 12);

  container.innerHTML = featured.map(card => createCardHtml(card)).join('');
}

// Render Explorer Grid with Filters & Pagination
function renderExplorer() {
  const container = document.getElementById('explorer-grid');
  if (!container) return;

  let filtered = pagesIndex;

  // Filter by Type
  if (currentFilterType !== 'all') {
    filtered = filtered.filter(p => p.type === currentFilterType);
  }

  // Filter by Category
  if (currentCategory) {
    filtered = filtered.filter(p => p.categories.includes(currentCategory));
  }

  // Filter by Search Query
  if (currentSearchQuery) {
    filtered = filtered.filter(p => 
      p.display_title.toLowerCase().includes(currentSearchQuery) ||
      p.categories.some(c => c.toLowerCase().includes(currentSearchQuery)) ||
      p.snippet.toLowerCase().includes(currentSearchQuery)
    );
  }

  // Update Count Indicator
  document.getElementById('explorer-count').textContent = `Showing ${filtered.length.toLocaleString()} articles`;

  // Calculate Pagination
  const totalPages = Math.ceil(filtered.length / itemsPerPage) || 1;
  if (currentPage > totalPages) currentPage = totalPages;
  if (currentPage < 1) currentPage = 1;

  const startIdx = (currentPage - 1) * itemsPerPage;
  const pageItems = filtered.slice(startIdx, startIdx + itemsPerPage);

  if (pageItems.length === 0) {
    container.innerHTML = `<div style="grid-column: 1/-1; text-align: center; padding: 4rem; color: var(--text-muted);">
      <i class="fa-solid fa-folder-open" style="font-size: 3rem; margin-bottom: 1rem; color: var(--primary);"></i>
      <h3>No Reborn Archives Match Your Filters</h3>
      <p>Try resetting categories or search queries.</p>
    </div>`;
  } else {
    container.innerHTML = pageItems.map(card => createCardHtml(card)).join('');
  }

  // Update Pagination Controls
  document.getElementById('page-indicator').textContent = `Page ${currentPage} of ${totalPages}`;
  document.getElementById('btn-prev').disabled = (currentPage === 1);
  document.getElementById('btn-next').disabled = (currentPage === totalPages);
}

function changePage(direction) {
  currentPage += direction;
  renderExplorer();
  window.scrollTo({ top: 400, behavior: 'smooth' });
}

// Create Card HTML
function createCardHtml(item) {
  const tags = item.categories.slice(0, 3).map(c => `<span class="tag-badge">${escapeHtml(c)}</span>`).join('');
  
  // Resolve image if available
  let imgHtml = '';
  if (item.image && imageMap[item.image]) {
    imgHtml = `<div style="width: 100%; height: 120px; border-radius: 8px; overflow: hidden; margin-bottom: 0.75rem; background: rgba(0,0,0,0.3); display: flex; align-items: center; justify-content: center;">
      <img src="${imageMap[item.image]}" alt="${escapeHtml(item.display_title)}" style="max-height: 100%; max-width: 100%; object-fit: contain;">
    </div>`;
  }

  return `
    <div class="wiki-card" onclick="openArticle('${escapeQuotes(item.title)}')">
      ${imgHtml}
      <div class="wiki-card-header">
        <span class="wiki-card-type">${item.type}</span>
      </div>
      <h3 class="wiki-card-title">${escapeHtml(item.display_title)}</h3>
      <p class="wiki-card-snippet">${escapeHtml(item.snippet)}</p>
      <div class="wiki-card-tags">
        ${tags}
      </div>
    </div>
  `;
}

// Render Categories in Select Dropdown
function renderCategoriesDropdown() {
  const select = document.getElementById('explorer-category-select');
  if (!select) return;

  const topCats = categories.slice(0, 60);
  select.innerHTML = '<option value="">All Categories</option>' + 
    topCats.map(c => `<option value="${escapeQuotes(c.name)}">${escapeHtml(c.name)} (${c.count})</option>`).join('');
}

// Open Article Modal & Display Full Rebranded Content
function openArticle(title) {
  if (title) {
    const encoded = encodeURIComponent(title).replace(/%20/g, '_');
    window.location.href = `/wiki/${encoded}`;
    return;
  }

  const modal = document.getElementById('article-modal');
  const modalTitle = document.getElementById('modal-title');
  const modalContent = document.getElementById('modal-content');
  const modalCats = document.getElementById('modal-categories');
  const modalBadge = document.getElementById('modal-type-badge');

  const pageData = fullPagesMap[title];

  if (!pageData) {
    alert('Archive not found');
    return;
  }

  modalTitle.textContent = pageData.display_title;
  modalBadge.textContent = pageData.type;

  modalCats.innerHTML = pageData.categories.map(c => `
    <span class="tag-badge" style="cursor: pointer;" onclick="closeArticleModal(); filterByCategory('${escapeQuotes(c)}');">${escapeHtml(c)}</span>
  `).join('');

  // Format Content
  let formattedText = pageData.text;

  // Replace image references or raw html if present
  let imageGallery = '';
  if (pageData.images && pageData.images.length > 0) {
    const validImages = pageData.images.filter(img => imageMap[img.url]);
    if (validImages.length > 0) {
      imageGallery = `<div style="margin: 1.5rem 0;">
        <h3 style="color: var(--primary); font-family: var(--font-sub); margin-bottom: 0.75rem;"><i class="fa-solid fa-images"></i> Asset Gallery (${validImages.length})</h3>
        <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 0.75rem; background: rgba(0,0,0,0.3); padding: 1rem; border-radius: 8px;">
          ${validImages.map(img => `
            <div style="text-align: center; background: rgba(255,255,255,0.03); padding: 6px; border-radius: 6px;">
              <img src="${imageMap[img.url]}" alt="${escapeHtml(img.name)}" style="max-width: 100%; height: 90px; object-fit: contain;" />
              <div style="font-size: 0.75rem; color: var(--text-dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin-top: 4px;">${escapeHtml(img.name)}</div>
            </div>
          `).join('')}
        </div>
      </div>`;
    }
  }

  // Format Text Paragraphs
  const paragraphs = formattedText
    .split('\n')
    .filter(p => p.trim())
    .map(p => {
      if (p.startsWith('=')) {
        const cleanH = p.replace(/^=+\s*/, '').replace(/\s*=+$/, '');
        return `<h3>${escapeHtml(cleanH)}</h3>`;
      }
      return `<p>${escapeHtml(p)}</p>`;
    })
    .join('');

  // Links List
  let linksSection = '';
  if (pageData.links && pageData.links.length > 0) {
    linksSection = `<div style="margin-top: 2rem; border-top: 1px solid var(--border); padding-top: 1rem;">
      <h3 style="color: var(--primary); font-family: var(--font-sub);"><i class="fa-solid fa-network-wired"></i> Related Reborn Links</h3>
      <div style="display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.75rem;">
        ${pageData.links.slice(0, 20).map(l => `
          <button class="btn-secondary" style="font-size: 0.8rem; padding: 4px 10px;" onclick="openArticle('${escapeQuotes(l.title)}')">${escapeHtml(l.title)}</button>
        `).join('')}
      </div>
    </div>`;
  }

  modalContent.innerHTML = imageGallery + paragraphs + linksSection;
  modal.classList.remove('hidden');
}

function closeArticleModal() {
  document.getElementById('article-modal').classList.add('hidden');
}

// Helpers
function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function escapeQuotes(str) {
  if (!str) return '';
  return str.replace(/'/g, "\\'").replace(/"/g, '&quot;');
}
