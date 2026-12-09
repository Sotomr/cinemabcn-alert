const tz = 'Europe/Madrid';
const dayFormat = new Intl.DateTimeFormat('sv-SE', {timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit'});
const formatter = options => new Intl.DateTimeFormat('ca-ES', {timeZone:tz,...options});
const longDate = formatter({weekday:'long',day:'numeric',month:'long'});
const shortDate = formatter({day:'numeric',month:'short'});
const shortDay = formatter({weekday:'short'});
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
export function moviesOn(films, key, cinema, now = new Date()) {
  return films.map(film => ({...film,sessions:(Array.isArray(film.sessions)?film.sessions:[])
    .filter(s => {
      const dt = new Date(s.at);
      return (!cinema||s.cinema===cinema) && Number.isFinite(dt.valueOf()) && (now===null||dt>=now) && dayKey(dt)===key;
    })
    .sort((a,b) => Date.parse(a.at)-Date.parse(b.at) || String(a.cinema).localeCompare(String(b.cinema),'ca'))
  })).filter(film => film.sessions.length)
    .sort((a,b) => (b.score??-1)-(a.score??-1) || a.title.localeCompare(b.title,'ca'));
}
export function bookingLink(value) {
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
function boot() {
  const el = id => document.getElementById(id);
  const elem = (tag,text,className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const now = new Date(), today = dayKey(now), days = rollingDays(now);
  let picked = today, pendingInstall;
  const status = (message,warning=false) => {
    el('status').textContent=message;
    el('status').dataset.warning=String(warning);
  };
  const checkDate = () => {
    if (!document.hidden && dayKey(new Date())!==today) window.location.reload();
  };
  document.addEventListener('visibilitychange',checkDate);
  setInterval(checkDate,60_000);
  el('range').textContent = shortDate.formatRange(days[0],days[6])+' · Hora de Barcelona';
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js').catch(() => {});
  window.addEventListener('beforeinstallprompt',event => {
    event.preventDefault();
    pendingInstall = event;
    el('install').hidden = false;
  });
  el('install').addEventListener('click',() => {
    if (!pendingInstall) return;
    pendingInstall.prompt();
    pendingInstall=undefined;
    el('install').hidden=true;
  });
  function render(data) {
    const {films,cinemas={},unavailable={}} = data??{};
    if (!Array.isArray(films) || !Number.isFinite(Date.parse(data.as_of)) || !Number.isFinite(Date.parse(data.before))) throw new Error('Dades no vàlides');
    const before = dayKey(new Date(data.before));
    const since = dayKey(new Date(Number.isFinite(Date.parse(data.start))?data.start:data.as_of));
    const entries = new Set([...Object.keys(cinemas),...Object.keys(unavailable)]);
    for (const film of films) for (const session of (film.sessions??[])) if (session.cinema) entries.add(session.cinema);
    for (const name of mandatory) if (![...entries].some(n => rankCinema(n)===rankCinema(name))) entries.add(name);
    const names = [...entries].sort((a,b) => rankCinema(a)-rankCinema(b)||a.localeCompare(b,'ca'));
    for (const name of names) {
      const option = elem('option',name+(rankCinema(name)<2?' · prioritari':''));
      option.value=name;
      el('cinema').append(option);
      const count = cinemas[name];
      const message = unavailable[name] ? 'Horaris no verificats: '+unavailable[name] : Number.isInteger(count)&&count>0 ? count+' sessions verificades en l’actualització' : 'Cap horari confirmat';
      el('venues').append(elem('li',name+' · '+message));
    }
    const show = () => {
      for (const child of el('days').children) child.setAttribute('aria-pressed',String(child.dataset.key===picked));
      el('selected').textContent=upper(longDate.format(dateKey(picked)));
      el('films').replaceChildren();
      const covered = picked>=since&&picked<before;
      const cinema = el('cinema').value;
      const matches = covered?moviesOn(films,picked,cinema):[];
      el('matches').textContent = matches.length
        ? matches.length+(matches.length===1?' pel·lícula amb sessions publicades':' pel·lícules amb sessions publicades')
        : !covered ? 'L’última actualització no cobreix aquest dia.'
        : unavailable[cinema] ? 'No hem pogut verificar els horaris d’aquest cinema.'
        : 'No hi ha sessions pendents confirmades per a aquesta selecció.';
      for (const film of matches) {
        const card=elem('article',null,'card');
        card.append(elem('h3',film.title));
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
          line.append(when,elem('span',[session.cinema,session.language,session.room].filter(Boolean).join(' · '),'meta'));
          const href=bookingLink(session.url);
          if(href) {
            const link=elem('a','Fitxa ↗');
            link.href=href;
            link.setAttribute('aria-label','Fitxa de '+film.title+' al '+session.cinema+' a les '+when.textContent);
            line.append(link);
          }
          times.append(line);
        }
        card.append(times);
        el('films').append(card);
      }
    };
    for (const day of days) {
      const key=dayKey(day), chip=elem('button',null,'day');
      chip.type='button';
      chip.dataset.key=key;
      chip.setAttribute('aria-label',longDate.format(day)+(key===today?', avui':''));
      chip.append(elem('span',shortDay.format(day).replace(/\.$/,'')),elem('b',formatter({day:'numeric'}).format(day)));
      chip.addEventListener('click',() => {picked=key;show();});
      el('days').append(chip);
    }
    el('cinema').addEventListener('change',show);
    el('filters').hidden=false;
    el('coverage').hidden=false;
    show();
  }
  async function load() {
    try {
      const response=await fetch('./guide.json',{cache:'no-store'});
      if (!response.ok) throw new Error('Sense guia');
      const firstSnapshot = !navigator.serviceWorker?.controller && 'caches' in window ? response.clone() : null;
      const data=await response.json();
      render(data);
      if (firstSnapshot) caches.open('butaca-guide-v1').then(cache => cache.put(
        new URL('./guide.json',location.href).href,firstSnapshot
      )).catch(() => {});
      const asOf = new Date(data.as_of), saved = response.headers.get('X-Butaca-Cached')==='1';
      const old = dayKey(asOf)!==today;
      status((saved?'Còpia desada. ':old?'Dades no actualitzades avui. ':'')+
        'Darrera actualització: '+shortDate.format(asOf)+' a les '+time.format(asOf)+'.',saved||old);
    } catch {
      status('No podem carregar la cartellera ara mateix. Torna-ho a provar quan tinguis connexió.',true);
    }
  }
  load();
}
if (typeof document!=='undefined') boot();
