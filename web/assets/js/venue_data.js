(() => {
    'use strict';

    const tabs = Array.from(document.querySelectorAll('[data-venue-tab]'));
    const panels = Array.from(document.querySelectorAll('[data-venue-panel]'));
    if (tabs.length === 0 || panels.length === 0) {
        return;
    }

    const selectTab = (tabId, updateUrl) => {
        const selectedTab = tabs.find((tab) => tab.dataset.tabId === tabId);
        const selectedPanel = panels.find((panel) => panel.dataset.venuePanel === tabId);
        if (!selectedTab || !selectedPanel) {
            return;
        }

        tabs.forEach((tab) => {
            const current = tab === selectedTab;
            tab.classList.toggle('is-current', current);
            if (current) {
                tab.setAttribute('aria-current', 'page');
            } else {
                tab.removeAttribute('aria-current');
            }
        });
        panels.forEach((panel) => {
            const current = panel === selectedPanel;
            panel.classList.toggle('is-current', current);
            panel.hidden = !current;
        });

        if (updateUrl) {
            const url = new URL(selectedTab.href, window.location.href);
            window.history.replaceState({}, '', url);
        }
    };

    tabs.forEach((tab) => {
        tab.addEventListener('click', (event) => {
            event.preventDefault();
            selectTab(tab.dataset.tabId || '', true);
        });
    });
})();
