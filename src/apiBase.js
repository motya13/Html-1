// src/apiBase.js

let apiBase = 'http://localhost:8000';

if (typeof window !== 'undefined') {
  const host = window.location.hostname;
  if (host === 'giftsrocket.online') {
    apiBase = 'https://api.giftsrocket.online';
  }
}

export default apiBase;
