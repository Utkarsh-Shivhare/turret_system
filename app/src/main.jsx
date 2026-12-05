import React from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from '../../tactical_fire_control_turret_hud.tsx';

const fit = () => {
  const h = window.visualViewport?.height ?? window.innerHeight;
  document.documentElement.style.setProperty('--app-h', `${h}px`);
};
fit();
window.visualViewport?.addEventListener('resize', fit);
window.addEventListener('resize', fit);
window.addEventListener('orientationchange', fit);

createRoot(document.getElementById('root')).render(<App />);
