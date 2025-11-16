// src/apiFetch.js
import apiBase from './apiBase';

export function tgInitHeader() {
  const init = window?.Telegram?.WebApp?.initData || '';
  return { 'X-TG-Init': init };
}

export function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}), ...tgInitHeader() };
  return fetch(`${apiBase}${path}`, { ...options, headers });
}
