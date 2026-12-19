import './guide.js';

const {snapshot, valid} = globalThis.ButacaGuide;
const refreshInterval = 5 * 60_000;
const tz = 'Europe/Madrid';
const dayFormat = new Intl.DateTimeFormat('sv-SE', {timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit'});
const formatter = options => new Intl.DateTimeFormat('ca-ES', {timeZone:tz,...options});
const longDate = formatter({weekday:'long',day:'numeric',month:'long'});
const shortDate = formatter({day:'numeric',month:'short'});
const shortDay = formatter({weekday:'short'});
const dayNumber = formatter({day:'numeric'});
const time = formatter({hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const formattedScore = new Intl.NumberFormat('ca-ES', {maximumFractionDigits:1,minimumFractionDigits:1});
const sources = {imdb:'IMDb',letterboxd:'Letterboxd',filmin:'Filmin',tmdb:'TMDb'};
const providers = {
  imdb:['IMDb','imdb.com'], filmaffinity:['FilmAffinity','filmaffinity.com'],
  filmin:['Filmin','filmin.es'], letterboxd:['Letterboxd','letterboxd.com']
};
const mandatory = ['Verdi','Mooby Balmes'];
export const dayKey = date => dayFormat.format(date);
const dateKey = key => new Date(key+'T12:00:00Z');
const upper = str => str.charAt(0).toUpperCase()+str.slice(1);
export function rollingDays(now = new Date()) {
  const local = dateKey(dayKey(now));
  return Array.from({length:7},(_,i) => {
    const day = new Date(local);
    day.setUTCDate(day.getUTCDate()+i);
    return day;
  });
}
const compareSessions = (a,b) => Date.parse(a.at)-Date.parse(b.at) || a.cinema?.localeCompare(b.cinema,'ca') || 0;
const searchKey = value => value.trim().normalize('NFD').replace(/\p{M}/gu,'').toLocaleLowerCase('ca');

export function moviesOn(films, key, cinema, now = new Date()) {
  return films.map(film => ({...film,sessions:(Array.isArray(film.sessions)?film.sessions:[])
    .filter(s => {
      const dt = new Date(s.at);
      return (!cinema||s.cinema===cinema) && Number.isFinite(dt.valueOf()) && (now===null||dt>now) && dayKey(dt)===key;
    })
    .sort(compareSessions)
  })).filter(film => film.sessions.length)
    .sort((a,b) => (b.score??-1)-(a.score??-1) || a.title.localeCompare(b.title,'ca'));
}
export function soonestSessions(movies) {
  return movies.flatMap(film => film.sessions.map(session => ({...film,sessions:[session]})))
    .sort((a,b) => compareSessions(a.sessions[0],b.sessions[0]));
}
export function searchWeek(films, query, keys, cinema, now) {
  const key = searchKey(query);
  const matchingFilms = films.filter(film => searchKey(film.title).includes(key));
  return keys.flatMap(day => {
    const venues = new Map();
    for (const film of moviesOn(matchingFilms,day,cinema,now)) {
      for (const session of film.sessions) {
        if (!venues.has(session.cinema)) venues.set(session.cinema,new Map());
        const movies = venues.get(session.cinema);
        if (!movies.has(film)) movies.set(film,{...film,sessions:[]});
        movies.get(film).sessions.push(session);
      }
    }
    const cinemas = [...venues.keys()].sort((a,b) => rankCinema(a)-rankCinema(b)||a.localeCompare(b,'ca'));
    return cinemas.length ? [{day,cinemas:cinemas.map(name => ({name,films:[...venues.get(name).values()]}))}] : [];
  });
}
export function selectionFromURL(url, keys, cinemas) {
  const params = new URL(url).searchParams;
  const day = params.get('dia'), cinema = params.get('cinema') ?? '';
  return {
    day:keys.includes(day) ? day : '',
    cinema:cinemas.find(name => searchKey(name) === searchKey(cinema)) ?? cinema,
    query:params.get('q') ?? '',
    order:params.get('ordre') === 'aviat' ? 'aviat' : ''
  };
}
export function selectionURL(url, selection) {
  const next = new URL(url);
  for (const [param,value] of Object.entries({
    dia:selection.day,cinema:selection.cinema,q:selection.query,ordre:selection.order
  })) {
    if (value && next.searchParams.get(param) !== value) next.searchParams.set(param,value);
    if (!value && next.searchParams.has(param)) next.searchParams.delete(param);
  }
  return next;
}
export function bookingLink(value) {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    return ['https:','http:'].includes(url.protocol)&&!url.username&&!url.password?url.href:null;
  } catch {return null;}
}
export function providerLinks(links = {}) {
  return Object.entries(providers).flatMap(([key,[name,domain]]) => {
    const item = links?.[key], href = bookingLink(item?.url);
    if (!href) return [];
    const url = new URL(href);
    if (url.protocol!=='https:' || ![domain,'www.'+domain].includes(url.hostname)) return [];
    return [{key, name, href, exact:item.exact===true}];
  });
}
function rankCinema(name) {
  if (/verdi/i.test(name)) return 0;
  if (/balmes/i.test(name)) return 1;
  return 2;
}
export function priorityWarnings(cinemas, unavailable) {
  return mandatory.flatMap(name => {
    const sameCinema = venue => rankCinema(venue) === rankCinema(name);
    return Object.keys(unavailable).some(sameCinema) ||
      !Object.keys(cinemas).some(venue => sameCinema(venue) && cinemas[venue] > 0) ? [name] : [];
  });
}

function boot() {
  const el = id => document.getElementById(id);
  const elem = (tag,text,className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  let days = [], today, data, names = [];
  let selection = selectionFromURL(location.href,rollingDays().map(dayKey),names);
  let nextStartTimer, lastRequest = -Infinity, loading = false, pendingInstall;
  let loadError = '', saved = false;
  const worker = navigator.serviceWorker;
  let registration;
  if (worker) {
    let controller = worker.controller;
    let reloading = false;
    worker.addEventListener('controllerchange',() => {
      if (controller && worker.controller && controller !== worker.controller && !reloading) {
        reloading = true;
        window.location.reload();
      }
      controller = worker.controller;
    });
    worker.register('./sw.js',{updateViaCache:'none'}).then(value => {registration = value;}).catch(() => {});
  }

  window.addEventListener('beforeinstallprompt',event => {
    event.preventDefault();
    pendingInstall = event;
    el('install').hidden = false;
  });
  el('install').addEventListener('click',() => {
    if (!pendingInstall) return;
    pendingInstall.prompt();
    pendingInstall = undefined;
    el('install').hidden = true;
  });

  function updateURL() {
    const url = selectionURL(location.href,selection);
    if (url.href !== location.href) history.replaceState(history.state,'',url);
  }

  function buildDays(now) {
    today = dayKey(now);
    days = rollingDays(now).map(dayKey);
    if (!days.includes(selection.day)) selection.day = '';
    el('range').textContent = shortDate.formatRange(dateKey(days[0]),dateKey(days[6]))+' · Hora de Barcelona';
    el('days').replaceChildren();
    for (const key of days) {
      const day = dateKey(key), chip = elem('button',null,'day');
      chip.type = 'button';
      chip.dataset.key = key;
      chip.setAttribute('aria-label',longDate.format(day)+(key === today ? ', avui' : ''));
      chip.append(elem('span',shortDay.format(day).replace(/\.$/,'')),elem('b',dayNumber.format(day)));
      chip.addEventListener('click',() => {
        selection.day = key;
        updateURL();
        show();
      });
      el('days').append(chip);
    }
    updateURL();
  }

  function syncControls() {
    // Keep an explicitly selected cinema even if a refreshed guide omits it.
    el('cinema').querySelector('[data-unlisted]')?.remove();
    if (selection.cinema && !names.includes(selection.cinema)) {
      const canonical = names.find(name => searchKey(name) === searchKey(selection.cinema));
      if (canonical) selection.cinema = canonical;
      else {
        const option = elem('option',selection.cinema);
        option.value = selection.cinema;
        option.dataset.unlisted = '';
        el('cinema').append(option);
      }
    }
    el('cinema').value = selection.cinema;
    el('query').value = selection.query;
    el('order').value = selection.order;
    updateURL();
  }

  function updateVenues() {
    const {films,cinemas={},unavailable={},coverage={}} = data;
    const entries = new Set([...Object.keys(cinemas),...Object.keys(unavailable)]);
    for (const film of films) for (const session of film.sessions) entries.add(session.cinema);
    for (const name of mandatory) {
      if (![...entries].some(venue => rankCinema(venue) === rankCinema(name))) entries.add(name);
    }
    names = [...entries].sort((a,b) => rankCinema(a)-rankCinema(b)||a.localeCompare(b,'ca'));
    el('cinema').replaceChildren(elem('option','Tots els cinemes'));
    el('cinema').firstElementChild.value = '';
    el('venues').replaceChildren();
    for (const name of names) {
      const option = elem('option',name+(rankCinema(name)<2?' · prioritari':''));
      option.value = name;
      el('cinema').append(option);
      const count = cinemas[name];
      const message = Object.hasOwn(unavailable,name) ? 'Horaris no verificats: '+unavailable[name]
        : count > 0 ? count+' sessions verificades en l’actualització' : 'Cap horari confirmat';
      const last = coverage[name]?.last_published_day;
      const until = last && Number.isFinite(Date.parse(last))
        ? ' · horaris publicats fins '+new Date(last+'T12:00:00').toLocaleDateString('ca',{weekday:'long',day:'numeric',month:'numeric'})
        : '';
      el('venues').append(elem('li',name+' · '+message+until));
    }
    const warnings = priorityWarnings(cinemas,unavailable);
    el('priority-warning').hidden = !warnings.length;
    el('priority-warning').textContent = warnings.length ? 'Horaris sense verificar · '+warnings.join(', ') : '';
    syncControls();
    el('filters').hidden = false;
    el('coverage').hidden = false;
  }

  function filmCard(film, heading = 'h3') {
    const card=elem('article',null,'card');
    card.append(elem(heading,film.title));
    const score=elem('p');
    if (typeof film.score==='number' && Number.isFinite(film.score)) {
      score.append(elem('strong','★ '+formattedScore.format(film.score)+'/10'));
      const notes=Object.entries(film.scores??{}).filter(([name,value])=>sources[name]&&Number.isFinite(value));
      if (notes.length) score.append(' · '+notes.map(([name,value])=>sources[name]+' '+formattedScore.format(value)).join(' · '));
      if (notes.length===1&&notes[0][0]==='tmdb') score.append(' (alternativa)');
    } else score.textContent='Encara sense nota verificada';
    card.append(score);
    const links = providerLinks(film.links);
    if (links.length) {
      const list = elem('ul',null,'source-links');
      list.setAttribute('aria-label','Fitxes i cerques de '+film.title);
      for (const {name,href,exact} of links) {
        const item=elem('li');
        const link=elem('a',name+(exact?'':' · Cerca'));
        link.href=href;
        link.setAttribute('aria-label',(exact?'Fitxa de ':'Cerca de ')+film.title+' a '+name);
        item.append(link);
        list.append(item);
      }
      card.append(list);
    }
    const times=elem('ul',null,'times');
    for (const session of film.sessions) {
      const line=elem('li');
      const when=elem('time',time.format(new Date(session.at)));
      when.dateTime=session.at;
      line.append(when,elem('span',[session.cinema,session.room].filter(Boolean).join(' · '),'meta'));
      if (session.language) line.append(elem('span',session.language,'language'));
      if (session.projection_format) line.append(elem('span',session.projection_format,'language'));
      for (const [url,label] of [[session.url,'Fitxa'],[session.ticket_url,'Entrades']]) {
        const href = bookingLink(url);
        if (!href) continue;
        const link = elem('a',label+' ↗');
        link.href = href;
        link.setAttribute('aria-label',label+' de '+film.title+' al '+session.cinema+' a les '+when.textContent);
        line.append(link);
      }
      times.append(line);
    }
    card.append(times);
    return card;
  }

  function updateStatus(now) {
    const asOf = data && new Date(data.as_of);
    const old = asOf && dayKey(asOf) !== dayKey(now);
    const messages = [];
    if (loadError === 'invalid') messages.push('La cartellera rebuda conté dades no vàlides.');
    if (loadError === 'network') messages.push('No s’ha pogut connectar per actualitzar la cartellera.');
    if (saved || (loadError && data)) messages.push('Mostrem la darrera còpia disponible.');
    if (old) messages.push('Dades no actualitzades avui.');
    if (asOf) messages.push('Darrera actualització: '+shortDate.format(asOf)+' a les '+time.format(asOf)+'.');
    if (messages.length) el('status').textContent = messages.join(' ');
    el('status').dataset.warning = String(Boolean(saved || old || loadError));
  }

  function show(now = new Date()) {
    if (dayKey(now) !== today) buildDays(now);
    updateStatus(now);
    if (!data) return;
    clearTimeout(nextStartTimer);
    const {films,unavailable={}} = data;
    const picked = selection.day || today, {cinema,query,order} = selection;
    const before = dayKey(new Date(data.before));
    const since = dayKey(new Date(data.start ?? data.as_of));
    const covered = day => day >= since && day < before;
    const searching = Boolean(query.trim());
    el('days').hidden = searching;
    el('order-filter').hidden = searching;
    for (const child of el('days').children) child.setAttribute('aria-pressed',String(child.dataset.key === picked));
    const results = el('films');
    results.replaceChildren();
    const empty = Object.hasOwn(unavailable,cinema) ? 'No hem pogut verificar els horaris d’aquest cinema.'
      : 'No hi ha sessions pendents confirmades per a aquesta selecció.';
    const countStatus = (count,singular,plural) => count+' '+(count === 1 ? singular : plural);
    let nextStart = Infinity;
    const track = movies => {
      for (const film of movies) for (const session of film.sessions) {
        nextStart = Math.min(nextStart,Date.parse(session.at));
      }
    };
    if (searching) {
      el('selected').textContent = 'Resultats dels propers set dies';
      const groups = searchWeek(films,query,days.filter(covered),cinema,now);
      let sessions = 0;
      for (const {day,cinemas} of groups) {
        const section = elem('section',null,'search-day');
        section.append(elem('h3',upper(longDate.format(dateKey(day)))));
        for (const {name,films:movies} of cinemas) {
          const venue = elem('section',null,'search-cinema');
          venue.append(elem('h4',name));
          const cards = elem('div',null,'film-grid');
          cards.append(...movies.map(film => filmCard(film,'h5')));
          venue.append(cards);
          section.append(venue);
          track(movies);
          sessions += movies.reduce((count,film) => count+film.sessions.length,0);
        }
        results.append(section);
      }
      el('matches').textContent = sessions ? countStatus(sessions,'sessió trobada','sessions trobades') : empty;
    } else {
      el('selected').textContent = upper(longDate.format(dateKey(picked)));
      const movies = covered(picked) ? moviesOn(films,picked,cinema,now) : [];
      const cards = order === 'aviat' ? soonestSessions(movies) : movies;
      el('matches').textContent = cards.length ? (order === 'aviat'
        ? countStatus(cards.length,'sessió pendent','sessions pendents')
        : countStatus(cards.length,'pel·lícula amb sessions publicades','pel·lícules amb sessions publicades'))
        : covered(picked) ? empty : 'L’última actualització no cobreix aquest dia.';
      results.append(...cards.map(film => filmCard(film)));
      track(movies);
    }
    results.classList.toggle('film-grid',!searching);
    if (Number.isFinite(nextStart) && !document.hidden) {
      nextStartTimer = setTimeout(show,Math.max(0,nextStart-Date.now()));
    }
  }

  async function load() {
    if (loading || Date.now()-lastRequest < refreshInterval) return;
    if (Number.isFinite(lastRequest)) registration?.update().catch(() => {});
    lastRequest = Date.now();
    loading = true;
    const uncontrolled = !worker?.controller;
    let error = 'network';
    try {
      const url = new URL('./guide.json',location.href);
      const response = await fetch(url,{cache:'no-store'});
      error = response.headers.get('X-Butaca-Error') === 'invalid' ? 'invalid' : 'network';
      if (response.ok) {
        error = 'invalid';
        const newData = await response.clone().json();
        if (valid(newData)) {
          data = newData;
          error = response.headers.get('X-Butaca-Error') ?? '';
          saved = response.headers.get('X-Butaca-Cached') === '1';
          updateVenues();
          if (uncontrolled && 'caches' in window) {
            caches.open(snapshot).then(async cache => {
              if (!await cache.match(url.href)) await cache.put(url.href,response);
            }).catch(() => {});
          }
        }
      }
    } catch {
      // Keep the displayed guide and retain the error for the stage that failed.
    } finally {
      loadError = error;
      loading = false;
      show();
    }
  }

  function foreground() {
    if (document.hidden) return;
    show();
    load();
  }
  document.addEventListener('visibilitychange',foreground);
  window.addEventListener('focus',foreground);
  window.addEventListener('pageshow',foreground);
  window.addEventListener('popstate',() => {
    selection = selectionFromURL(location.href,days,names);
    syncControls();
    show();
  });
  setInterval(() => {
    if (dayKey(new Date()) !== today) foreground();
  },60_000);
  for (const [id,event,key] of [['cinema','change','cinema'],['query','input','query'],['order','change','order']]) {
    el(id).addEventListener(event,() => {
      selection[key] = el(id).value;
      updateURL();
      show();
    });
  }
  foreground();
}
if (typeof document !== 'undefined') boot();
