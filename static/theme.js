'use strict';

const themeKey = 'fincom-theme';

function setTheme(theme, remember = true) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === 'dark' ? '#1b2944' : '#f5f6fb';
  if (remember) {
    try {
      localStorage.setItem(themeKey, theme);
    } catch {
      // The theme still works while this tab is open.
    }
  }
}

try {
  setTheme(localStorage.getItem(themeKey) === 'light' ? 'light' : 'dark', false);
} catch {
  setTheme('dark', false);
}
