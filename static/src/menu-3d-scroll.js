/* KafeYar — light 3D scroll for the public menu.
   Uses the already self-hosted GSAP + ScrollTrigger. No WebGL, no CDN.
   Only transform/opacity are animated; prefers-reduced-motion disables it. */
(function () {
  'use strict';

  var gsap = window.gsap;
  var ScrollTrigger = window.ScrollTrigger;
  var reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var enabled = !!(gsap && ScrollTrigger && !reduce);

  // Signal for menu-experience.js: it must not run its old flat reveal tween.
  window.Kafeyar3DMenu = enabled;
  if (!enabled) { return; }

  gsap.registerPlugin(ScrollTrigger);
  document.documentElement.classList.add('mlx-3d-enabled');

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  var canHover = !!(window.matchMedia && window.matchMedia('(hover: hover)').matches);
  var grids = Array.prototype.slice.call(document.querySelectorAll('.mlx-grid'));

  grids.forEach(function (grid) {
    var cards = Array.prototype.slice.call(grid.querySelectorAll('.mlx-card'));
    if (!cards.length) { return; }

    cards.forEach(function (card) {
      card._mlxHover = { depth: 0 };
      gsap.set(card, { transformPerspective: 1100, transformOrigin: '50% 50%' });
    });

    var setters = cards.map(function (card) {
      return {
        z: gsap.quickSetter(card, 'z', 'px'),
        ry: gsap.quickSetter(card, 'rotationY', 'deg'),
        s: gsap.quickSetter(card, 'scale'),
        y: gsap.quickSetter(card, 'y', 'px'),
        o: gsap.quickSetter(card, 'opacity')
      };
    });

    function render() {
      var vh = window.innerHeight || document.documentElement.clientHeight || 800;
      var gridBox = grid.getBoundingClientRect();
      var gridCenterX = gridBox.left + gridBox.width / 2;

      cards.forEach(function (card, i) {
        var box = card.getBoundingClientRect();
        if (!box.width || !box.height) { return; } // filtered/hidden card

        var centerY = box.top + box.height / 2;
        var proximity = clamp(1 - Math.abs(centerY - vh / 2) / (vh * 0.72 + box.height / 2), 0, 1);
        var p = proximity * proximity * (3 - 2 * proximity); // smoothstep

        var centerX = box.left + box.width / 2;
        var side = clamp((centerX - gridCenterX) / Math.max(1, gridBox.width / 2), -1, 1);
        var set = setters[i];
        var hover = card._mlxHover ? card._mlxHover.depth : 0;

        set.z(-78 + p * 118 + hover);
        set.ry(side * 7 * (0.35 + p * 0.65));
        set.s(0.955 + p * 0.055);
        set.y((1 - p) * 16);
        set.o(0.62 + p * 0.38);
      });
    }

    cards.forEach(function (card) { card._mlx3dRender = render; });

    ScrollTrigger.create({
      trigger: grid,
      start: 'top bottom',
      end: 'bottom top',
      scrub: true,
      onUpdate: render,
      onRefresh: render
    });
    render();

    if (canHover) {
      cards.forEach(function (card) {
        var boost = card._mlxHover;
        card.addEventListener('mouseenter', function () {
          gsap.to(boost, {
            depth: 26, duration: 0.38, ease: 'power2.out', overwrite: true,
            onUpdate: card._mlx3dRender
          });
        });
        card.addEventListener('mouseleave', function () {
          gsap.to(boost, {
            depth: 0, duration: 0.45, ease: 'power3.out', overwrite: true,
            onUpdate: card._mlx3dRender
          });
        });
      });
    }
  });

  // Small public hook for e2e checks and for filtering code if needed later.
  window.Kafeyar3DMenu = {
    enabled: true,
    refresh: function () { ScrollTrigger.refresh(); }
  };
})();
