// Client-side interactions for Digimon Master Reborn Wiki

(function() {
  let searchIndex = [];
  let isIndexLoaded = false;

  // Load search index
  function loadSearchIndex() {
    if (isIndexLoaded) return;
    fetch('/public/data/pages_index.json')
      .then(res => res.json())
      .then(data => {
        searchIndex = data;
        isIndexLoaded = true;
      })
      .catch(err => console.error('Failed to load search index:', err));
  }

  document.addEventListener('DOMContentLoaded', function() {
    loadSearchIndex();

    const searchInput = document.getElementById('dmr-search-input');
    const searchDropdown = document.getElementById('dmr-search-dropdown');
    const searchForm = document.getElementById('dmr-search-form');

    if (!searchInput || !searchDropdown) return;

    let selectedIndex = -1;
    let currentResults = [];

    function renderDropdown(results) {
      currentResults = results;
      selectedIndex = -1;

      if (!results.length) {
        searchDropdown.innerHTML = '<div style="padding: 12px; color: #72777d; font-size: 0.88rem; text-align: center;">No matching pages found</div>';
        searchDropdown.style.display = 'block';
        return;
      }

      let html = '';
      results.forEach((item, idx) => {
        const imgTag = item.image 
          ? `<img src="${item.image}" class="dmr-search-item-img" onerror="this.style.display='none'">` 
          : `<div class="dmr-search-item-img" style="display:flex;align-items:center;justify-content:center;color:#aaa;font-size:0.7rem;">DMR</div>`;
        
        const badge = item.categories && item.categories.length 
          ? `<span class="dmr-search-item-badge">${item.categories[0]}</span>` 
          : '';

        html += `
          <a href="/wiki/${encodeURIComponent(item.title)}" class="dmr-search-item" data-index="${idx}">
            ${imgTag}
            <div class="dmr-search-item-content">
              <div class="dmr-search-item-title">${escapeHtml(item.display_title || item.title)}</div>
            </div>
            ${badge}
          </a>
        `;
      });

      searchDropdown.innerHTML = html;
      searchDropdown.style.display = 'block';
    }

    function hideDropdown() {
      searchDropdown.style.display = 'none';
      selectedIndex = -1;
    }

    function escapeHtml(str) {
      if (!str) return '';
      return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // Input event for instant search
    searchInput.addEventListener('input', function(e) {
      const query = this.value.trim().toLowerCase();
      if (!query) {
        hideDropdown();
        return;
      }

      if (!isIndexLoaded) {
        loadSearchIndex();
      }

      // Filter matches
      const matches = [];
      const queryTokens = query.split(/\s+/).filter(t => t.length > 0);

      for (let i = 0; i < searchIndex.length; i++) {
        const item = searchIndex[i];
        const titleLower = (item.title || '').toLowerCase();
        const displayLower = (item.display_title || '').toLowerCase();
        const snippetLower = (item.snippet || '').toLowerCase();

        // Exact match gets highest priority
        if (titleLower === query || displayLower === query) {
          matches.unshift(item);
          continue;
        }

        // Starts with match
        if (titleLower.startsWith(query) || displayLower.startsWith(query)) {
          matches.push(item);
          continue;
        }

        // Token match
        let allTokensMatch = true;
        for (let t of queryTokens) {
          if (!titleLower.includes(t) && !displayLower.includes(t) && !snippetLower.includes(t)) {
            allTokensMatch = false;
            break;
          }
        }

        if (allTokensMatch) {
          matches.push(item);
        }

        if (matches.length >= 20) break;
      }

      renderDropdown(matches.slice(0, 15));
    });

    // Keyboard navigation
    searchInput.addEventListener('keydown', function(e) {
      const items = searchDropdown.querySelectorAll('.dmr-search-item');
      if (!items.length || searchDropdown.style.display === 'none') return;

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        selectedIndex = (selectedIndex + 1) % items.length;
        updateActiveItem(items);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        selectedIndex = (selectedIndex - 1 + items.length) % items.length;
        updateActiveItem(items);
      } else if (e.key === 'Enter') {
        if (selectedIndex >= 0 && selectedIndex < currentResults.length) {
          e.preventDefault();
          window.location.href = `/wiki/${encodeURIComponent(currentResults[selectedIndex].title)}`;
        }
      } else if (e.key === 'Escape') {
        hideDropdown();
      }
    });

    function updateActiveItem(items) {
      items.forEach((item, idx) => {
        if (idx === selectedIndex) {
          item.classList.add('active');
          item.scrollIntoView({ block: 'nearest' });
        } else {
          item.classList.remove('active');
        }
      });
    }

    // Close dropdown on click outside
    document.addEventListener('click', function(e) {
      if (!e.target.closest('.dmr-search-wrapper')) {
        hideDropdown();
      }
    });

    // Form submit
    if (searchForm) {
      searchForm.addEventListener('submit', function(e) {
        if (selectedIndex >= 0 && selectedIndex < currentResults.length) {
          e.preventDefault();
          window.location.href = `/wiki/${encodeURIComponent(currentResults[selectedIndex].title)}`;
        }
      });
    }
  });
})();
