(function (root) {
  'use strict';

  var XLINK_NS = 'http://www.w3.org/1999/xlink';
  var PROXY_ATTR = 'data-bmad-svg-proxy';
  var URI_RE = /^(?:([a-zA-Z][a-zA-Z0-9+.-]*):)?(?:\/\/([^/?#]*))?([^?#]*)(?:\?([^#]*))?(?:#(.*))?$/;

  var initializedContexts = typeof WeakMap === 'function' ? new WeakMap() : null;

  function safeDecode(value) {
    if (!value) {
      return '';
    }
    try {
      return decodeURIComponent(value);
    } catch (_) {
      return value;
    }
  }

  function parseUri(raw) {
    var m = URI_RE.exec(raw);
    if (!m) {
      return null;
    }
    var authority = m[2] || '';
    var hostPort = authority.indexOf('@') >= 0 ? authority.slice(authority.lastIndexOf('@') + 1) : authority;
    var hostname = hostPort.replace(/:\d+$/, '').toLowerCase();
    return {
      scheme: m[1] ? m[1].toLowerCase() : '',
      authority: authority,
      hostname: hostname,
      path: m[3] || '',
      query: m[4] || '',
      fragment: typeof m[5] === 'string' ? m[5] : null,
    };
  }

  function classifyHref(rawHref) {
    if (!rawHref || typeof rawHref !== 'string') {
      return 'ignore';
    }
    var trimmed = rawHref.trim();
    if (!trimmed) {
      return 'ignore';
    }
    var parsed = parseUri(trimmed);
    if (!parsed || !parsed.scheme) {
      return 'internal';
    }
    if (parsed.scheme === 'vscode-resource' || parsed.scheme === 'vscode-webview-resource') {
      return 'cdn';
    }
    if (parsed.scheme === 'http' || parsed.scheme === 'https') {
      if (parsed.hostname === 'vscode-cdn.net' || parsed.hostname.endsWith('.vscode-cdn.net')) {
        return 'cdn';
      }
      return 'external';
    }
    return 'external';
  }

  function isInterceptableHref(rawHref) {
    var kind = classifyHref(rawHref);
    return kind === 'internal' || kind === 'cdn';
  }

  function getRawHref(anchor) {
    if (!anchor) {
      return '';
    }
    var href =
      (anchor.getAttribute && anchor.getAttribute('href')) ||
      (anchor.getAttributeNS && anchor.getAttributeNS(XLINK_NS, 'href')) ||
      (anchor.getAttribute && anchor.getAttribute('xlink:href')) ||
      '';
    return String(href).trim();
  }

  function normalizeFsPathname(rawPath) {
    if (!rawPath) {
      return null;
    }
    var decoded = safeDecode(rawPath).replace(/\\/g, '/');
    if (/^\/file\/\/+/i.test(decoded) || /^\/file\/+(?=[A-Za-z]:)/i.test(decoded)) {
      decoded = '/' + decoded.replace(/^\/file\/+/i, '');
    } else {
      decoded = decoded.replace(/^\/+/, '/');
    }
    decoded = decoded.replace(/^\/([A-Za-z]):/, function (_, drive) {
      return '/' + drive.toLowerCase() + ':';
    });
    return decoded || null;
  }

  function extractFsPathFromUriOrPath(uriOrPath) {
    if (!uriOrPath || typeof uriOrPath !== 'string') {
      return null;
    }
    var trimmed = uriOrPath.trim();
    if (!trimmed) {
      return null;
    }
    if (/^[A-Za-z]:[\\/]/.test(trimmed)) {
      return normalizeFsPathname('/' + trimmed);
    }
    var parsed = parseUri(trimmed);
    if (!parsed || !parsed.path) {
      return null;
    }
    return normalizeFsPathname(parsed.path);
  }

  function normalizePosixPath(posixPath) {
    var trailingSlash = posixPath.length > 1 && posixPath.endsWith('/');
    var isAbs = posixPath.startsWith('/');
    var parts = posixPath.split('/');
    var stack = [];
    for (var i = 0; i < parts.length; i++) {
      var seg = parts[i];
      if (!seg || seg === '.') {
        continue;
      }
      if (seg === '..') {
        if (stack.length > 0 && stack[stack.length - 1] !== '..') {
          stack.pop();
        } else if (!isAbs) {
          stack.push('..');
        }
      } else {
        stack.push(seg);
      }
    }
    var joined = (isAbs ? '/' : '') + stack.join('/');
    if (!joined) {
      return isAbs ? '/' : '.';
    }
    return trailingSlash && !joined.endsWith('/') ? joined + '/' : joined;
  }

  function resolvePosixPath(baseDir, relPath) {
    if (relPath.startsWith('/')) {
      return normalizePosixPath(relPath);
    }
    var prefix = baseDir.endsWith('/') ? baseDir : baseDir + '/';
    return normalizePosixPath(prefix + relPath);
  }

  function getPreviewSourceInfo(doc) {
    if (!doc) {
      return null;
    }
    if (typeof doc.getElementById === 'function') {
      var meta = doc.getElementById('vscode-markdown-preview-data');
      if (meta && typeof meta.getAttribute === 'function') {
        var rawSettings = meta.getAttribute('data-settings');
        if (rawSettings) {
          try {
            var settings = JSON.parse(rawSettings);
            if (settings && typeof settings.source === 'string' && settings.source.trim()) {
              var metaPath = extractFsPathFromUriOrPath(settings.source);
              if (metaPath) {
                return { path: normalizePosixPath(metaPath), isDir: metaPath.endsWith('/') };
              }
            }
          } catch (_) {
            // Fall through to <base href> fallback.
          }
        }
      }
    }
    if (typeof doc.querySelector === 'function') {
      var baseEl = doc.querySelector('base[href]');
      if (baseEl && typeof baseEl.getAttribute === 'function') {
        var baseHref = baseEl.getAttribute('href');
        var basePath = extractFsPathFromUriOrPath(baseHref);
        if (basePath) {
          return { path: normalizePosixPath(basePath), isDir: basePath.endsWith('/') };
        }
      }
    }
    return null;
  }

  function computeRelativeHref(sourceInfo, targetPathname) {
    var normTarget = normalizePosixPath(targetPathname);
    if (!sourceInfo || !sourceInfo.path) {
      return normTarget;
    }
    var fromParts = sourceInfo.path.split('/').filter(Boolean);
    var fromDir = sourceInfo.isDir ? fromParts : fromParts.slice(0, -1);
    var toParts = normTarget.split('/').filter(Boolean);

    var common = 0;
    while (common < fromDir.length && common < toParts.length && fromDir[common] === toParts[common]) {
      common++;
    }
    var ups = [];
    for (var i = common; i < fromDir.length; i++) {
      ups.push('..');
    }
    var rel = ups.concat(toParts.slice(common)).join('/');
    if (!rel) {
      return toParts.length > 0 ? toParts[toParts.length - 1] : '.';
    }
    return rel;
  }

  function normalizeTargetHref(rawHref, doc) {
    var trimmed = rawHref.trim();
    var kind = classifyHref(trimmed);
    if (kind !== 'cdn') {
      return trimmed;
    }
    var parsed = parseUri(trimmed);
    if (!parsed) {
      return trimmed;
    }
    var targetFsPath = normalizeFsPathname(parsed.path);
    if (!targetFsPath) {
      return trimmed;
    }
    var sourceInfo = getPreviewSourceInfo(doc);
    var relPath = computeRelativeHref(sourceInfo, targetFsPath);
    var hashSuffix = parsed.fragment !== null && parsed.fragment !== '' ? '#' + parsed.fragment : '';
    return relPath + hashSuffix;
  }

  function extractSameDocFragment(normalizedHref, doc) {
    if (!normalizedHref) {
      return null;
    }
    if (normalizedHref.charAt(0) === '#') {
      return normalizedHref.length > 1 ? normalizedHref.slice(1) : null;
    }
    var hashIdx = normalizedHref.indexOf('#');
    if (hashIdx <= 0 || hashIdx >= normalizedHref.length - 1) {
      return null;
    }
    var sourceInfo = getPreviewSourceInfo(doc);
    if (!sourceInfo || sourceInfo.isDir || !sourceInfo.path) {
      return null;
    }
    var pathPart = safeDecode(normalizedHref.slice(0, hashIdx));
    var fragPart = normalizedHref.slice(hashIdx + 1);
    var lastSlash = sourceInfo.path.lastIndexOf('/');
    var baseDir = lastSlash >= 0 ? sourceInfo.path.slice(0, lastSlash + 1) : '/';
    var resolved = resolvePosixPath(baseDir, pathPart);
    if (resolved === sourceInfo.path) {
      return fragPart;
    }
    return null;
  }

  function stripNavigationAttributes(anchor) {
    if (!anchor) {
      return;
    }
    var hasTarget = typeof anchor.hasAttribute === 'function' ? anchor.hasAttribute('target') : true;
    if (hasTarget && typeof anchor.removeAttribute === 'function') {
      anchor.removeAttribute('target');
    }
    var hasNsShow =
      typeof anchor.hasAttributeNS === 'function'
        ? anchor.hasAttributeNS(XLINK_NS, 'show')
        : typeof anchor.getAttributeNS === 'function'
          ? anchor.getAttributeNS(XLINK_NS, 'show') !== null
          : true;
    if (hasNsShow && typeof anchor.removeAttributeNS === 'function') {
      anchor.removeAttributeNS(XLINK_NS, 'show');
    }
    var hasPrefixedShow = typeof anchor.hasAttribute === 'function' ? anchor.hasAttribute('xlink:show') : true;
    if (hasPrefixedShow && typeof anchor.removeAttribute === 'function') {
      anchor.removeAttribute('xlink:show');
    }
  }

  function sanitizeSvgLinks(scopeRoot) {
    if (!scopeRoot || typeof scopeRoot.querySelectorAll !== 'function') {
      return;
    }
    var anchors = scopeRoot.querySelectorAll('svg a');
    for (var i = 0; i < anchors.length; i++) {
      var anchor = anchors[i];
      var rawHref = getRawHref(anchor);
      if (isInterceptableHref(rawHref)) {
        stripNavigationAttributes(anchor);
      }
    }
  }

  function isProxyElement(node) {
    var cur = node;
    while (cur) {
      if (cur.nodeType === 1 && typeof cur.getAttribute === 'function' && cur.getAttribute(PROXY_ATTR) === 'true') {
        return true;
      }
      cur = cur.parentNode || cur.parentElement || null;
    }
    return false;
  }

  function findSvgAnchor(target) {
    var cur = target;
    if (cur && cur.nodeType && cur.nodeType !== 1) {
      cur = cur.parentElement || cur.parentNode || null;
    }
    var foundAnchor = null;
    while (cur) {
      var tag = (cur.localName || cur.tagName || '').toLowerCase();
      if (!foundAnchor && tag === 'a') {
        if (typeof cur.getAttribute === 'function' && cur.getAttribute(PROXY_ATTR) === 'true') {
          return null;
        }
        foundAnchor = cur;
      }
      if (tag === 'svg' && foundAnchor) {
        return foundAnchor;
      }
      cur = cur.parentElement || cur.parentNode || null;
    }
    return null;
  }

  function stopBrowserNavigation(event) {
    if (typeof event.preventDefault === 'function') {
      event.preventDefault();
    }
    if (typeof event.stopPropagation === 'function') {
      event.stopPropagation();
    }
    if (typeof event.stopImmediatePropagation === 'function') {
      event.stopImmediatePropagation();
    }
  }

  function createSyntheticClick(win, doc) {
    var MouseEventCtor = (win && win.MouseEvent) || (typeof MouseEvent === 'function' ? MouseEvent : null);
    if (MouseEventCtor) {
      return new MouseEventCtor('click', {
        bubbles: true,
        cancelable: true,
      });
    }
    if (doc && typeof doc.createEvent === 'function') {
      var evt = doc.createEvent('MouseEvents');
      evt.initMouseEvent('click', true, true, win || null, 1, 0, 0, 0, 0, false, false, false, false, 0, null);
      return evt;
    }
    return { type: 'click', bubbles: true, cancelable: true, isTrusted: false };
  }

  function initPreviewSvgLinks(win, doc) {
    if (!win || !doc) {
      return null;
    }
    if (initializedContexts && initializedContexts.has(win)) {
      var existing = initializedContexts.get(win);
      existing.refresh();
      return existing;
    }

    var isDispatchingProxy = false;
    var trackedSubTargets = [];
    var trackedObjects = [];

    function dispatchProxyLink(targetHref) {
      if (isDispatchingProxy || !targetHref) {
        return;
      }
      var proxy = doc.createElement('a');
      proxy.setAttribute('href', targetHref);
      proxy.setAttribute('data-href', targetHref);
      proxy.setAttribute(PROXY_ATTR, 'true');
      if (proxy.style) {
        proxy.style.display = 'none';
      }
      var container = doc.body || doc.documentElement;
      isDispatchingProxy = true;
      try {
        container.appendChild(proxy);
        var clickEvent = createSyntheticClick(win, doc);
        proxy.dispatchEvent(clickEvent);
      } finally {
        isDispatchingProxy = false;
        if (proxy.parentNode) {
          proxy.parentNode.removeChild(proxy);
        }
      }
    }

    function handleClickCapture(event) {
      if (!event || isDispatchingProxy || isProxyElement(event.target)) {
        return;
      }
      var svgAnchor = findSvgAnchor(event.target);
      if (!svgAnchor) {
        return;
      }
      var rawHref = getRawHref(svgAnchor);
      if (!isInterceptableHref(rawHref)) {
        return;
      }

      stripNavigationAttributes(svgAnchor);
      stopBrowserNavigation(event);

      if (event.type === 'auxclick') {
        return;
      }

      var normalizedHref = normalizeTargetHref(rawHref, doc);
      var sameDocFrag = extractSameDocFragment(normalizedHref, doc);
      if (sameDocFrag) {
        var decodedFrag = safeDecode(sameDocFrag);
        var targetEl =
          (typeof doc.getElementById === 'function' &&
            (doc.getElementById(decodedFrag) || doc.getElementById(sameDocFrag))) ||
          null;
        if (targetEl && typeof targetEl.scrollIntoView === 'function') {
          targetEl.scrollIntoView({ behavior: 'smooth' });
          return;
        }
      }

      dispatchProxyLink(normalizedHref);
    }

    function bindSubDocument(subDoc) {
      if (!subDoc) {
        return;
      }
      sanitizeSvgLinks(subDoc);
      var eventTarget = subDoc.defaultView || subDoc;
      if (trackedSubTargets.indexOf(eventTarget) >= 0) {
        return;
      }
      trackedSubTargets.push(eventTarget);
      if (typeof eventTarget.addEventListener === 'function') {
        eventTarget.addEventListener('click', handleClickCapture, true);
        eventTarget.addEventListener('auxclick', handleClickCapture, true);
      }
    }

    function hasTrackedObject(obj) {
      for (var i = 0; i < trackedObjects.length; i++) {
        if (trackedObjects[i].obj === obj) {
          return true;
        }
      }
      return false;
    }

    function bindObjectElements(scopeRoot) {
      if (!scopeRoot || typeof scopeRoot.querySelectorAll !== 'function') {
        return;
      }
      var objects = scopeRoot.querySelectorAll('object');
      for (var i = 0; i < objects.length; i++) {
        var obj = objects[i];
        if (!hasTrackedObject(obj)) {
          (function (targetObj) {
            var onLoad = function () {
              try {
                bindSubDocument(targetObj.contentDocument);
              } catch (_) {
                // Ignore cross-origin <object> documents.
              }
            };
            trackedObjects.push({ obj: targetObj, onLoad: onLoad });
            if (typeof targetObj.addEventListener === 'function') {
              targetObj.addEventListener('load', onLoad);
            }
          })(obj);
        }
        try {
          if (obj.contentDocument) {
            bindSubDocument(obj.contentDocument);
          }
        } catch (_) {
          // Ignore cross-origin <object> documents.
        }
      }
    }

    function refreshAll() {
      sanitizeSvgLinks(doc);
      bindObjectElements(doc);
    }

    if (typeof win.addEventListener === 'function') {
      win.addEventListener('click', handleClickCapture, true);
      win.addEventListener('auxclick', handleClickCapture, true);
    }

    refreshAll();
    if (doc.readyState === 'loading' && typeof doc.addEventListener === 'function') {
      doc.addEventListener('DOMContentLoaded', refreshAll);
    }

    var ObserverCtor = (win && win.MutationObserver) || (typeof MutationObserver === 'function' ? MutationObserver : null);
    var observer = null;
    if (ObserverCtor && doc.documentElement) {
      observer = new ObserverCtor(function () {
        refreshAll();
      });
      observer.observe(doc.documentElement, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ['href', 'target', 'xlink:href', 'xlink:show', 'show'],
      });
    }

    var controller = {
      refresh: refreshAll,
      disconnect: function () {
        if (observer) {
          observer.disconnect();
        }
        if (initializedContexts) {
          initializedContexts.delete(win);
        }
        if (typeof win.removeEventListener === 'function') {
          win.removeEventListener('click', handleClickCapture, true);
          win.removeEventListener('auxclick', handleClickCapture, true);
        }
        if (typeof doc.removeEventListener === 'function') {
          doc.removeEventListener('DOMContentLoaded', refreshAll);
        }
        for (var i = 0; i < trackedSubTargets.length; i++) {
          var subTarget = trackedSubTargets[i];
          if (subTarget && typeof subTarget.removeEventListener === 'function') {
            subTarget.removeEventListener('click', handleClickCapture, true);
            subTarget.removeEventListener('auxclick', handleClickCapture, true);
          }
        }
        trackedSubTargets.length = 0;
        for (var j = 0; j < trackedObjects.length; j++) {
          var rec = trackedObjects[j];
          if (rec.obj && typeof rec.obj.removeEventListener === 'function') {
            rec.obj.removeEventListener('load', rec.onLoad);
          }
        }
        trackedObjects.length = 0;
      },
    };

    if (initializedContexts) {
      initializedContexts.set(win, controller);
    }
    return controller;
  }

  var api = {
    XLINK_NS: XLINK_NS,
    PROXY_ATTR: PROXY_ATTR,
    classifyHref: classifyHref,
    isInterceptableHref: isInterceptableHref,
    normalizeTargetHref: normalizeTargetHref,
    extractSameDocFragment: extractSameDocFragment,
    sanitizeSvgLinks: sanitizeSvgLinks,
    initPreviewSvgLinks: initPreviewSvgLinks,
  };

  if (root && root.window && root.document) {
    initPreviewSvgLinks(root.window, root.document);
  }

  if (typeof module === 'object' && module && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.BmadPreviewSvgLinks = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
