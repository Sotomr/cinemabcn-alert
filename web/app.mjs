import './guide.js';

const {snapshot, valid} = globalThis.ButacaGuide;
const refreshInterval = 5 * 60_000;
const tz = 'Europe/Madrid';
const dayFormat = new Intl.DateTimeFormat('sv-SE', {timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit'});
const formatter = options => new Intl.DateTimeFormat('ca-ES', {timeZone:tz,...options});
const longDate = formatter({weekday:'long',day:'numeric',month:'long'});
const shortDate = formatter({day:'numeric',month:'short'});
const shortDay = formatter({weekday:'short'});
const time = formatter({hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const formattedScore = new Intl.NumberFormat('ca-ES', {maximumFractionDigits:1,minimumFractionDigits:1});
const sources = {imdb:'IMDb',letterboxd:'Letterboxd',filmaffinity:'FilmAffinity',tmdb:'TMDb'};
const providers = {
  imdb:['IMDb','imdb.com'], filmaffinity:['FilmAffinity','filmaffinity.com'],
  letterboxd:['Letterboxd','letterboxd.com']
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
export function dateChoices(now=new Date()) {
  const today=dayKey(now);
  return [...rollingDays(now).map(day=>({key:dayKey(day),day,today:dayKey(day)===today})),{key:'',day:null,today:false}];
}
const titleNorm = value => String(value??'').toLowerCase().normalize('NFD')
  .replace(/\p{M}/gu,'').replace(/([a-z])['’](?=[a-z])/g,'$1 ')
  .replace(/[^\p{L}\p{N}]+/gu,' ').trim();
const titleKey = title => titleNorm(title).replace(/\s/g,'');
const imdbId = film => film.links?.imdb?.exact===true
  ? /\/title\/(tt[0-9]{7,12})(?:\/|$)/.exec(film.links.imdb.url)?.[1] : undefined;
const namesFor = film => [film.title,film.original_title,...(Array.isArray(film.aliases)?film.aliases:[])].filter(x=>typeof x==='string');
const sameYear = (a,b) => !a||!b||String(a)===String(b);
const scoreValid = value => Number.isFinite(value)&&value>=0&&value<=10;
const notesFor = film => Object.entries(film.scores??{}).filter(([name,value])=>sources[name]&&scoreValid(value));
const rankingSource = film => scoreValid(film.scores?.imdb) ? 'imdb' : null;
export function scoreFrom(film) {
  const source = rankingSource(film);
  return source ? film.scores[source] : null;
}
export function guideStatus({asOf, today, cached, source, missingCore=[]}) {
  const stale = dayKey(asOf) !== today;
  const detail = [];
  if (cached) detail.push('Còpia desada al dispositiu.');
  if (source==='backup') detail.push('El servidor mostra la còpia de reserva.');
  else if (source==='github' && !cached) detail.push('Cartellera automàtica.');
  if (stale) detail.push('No s’ha actualitzat avui.');
  if (missingCore.length) detail.push('Sense horaris verificats: '+missingCore.join(', ')+'.');
  detail.push('Última actualització: '+shortDate.format(asOf)+' a les '+time.format(asOf)+'.');
  return {message:detail.join(' '), warning:cached||stale||source==='backup'||missingCore.length>0};
}
export function artworkUrl(path, type='poster') {
  if(typeof path!=='string'||!/^\/[A-Za-z0-9_-]{1,120}\.jpg$/.test(path) || !['poster','backdrop'].includes(type)) return null;
  return 'https://image.tmdb.org/t/p/'+(type==='poster'?'w342':'w1280')+path;
}
export function featuredFilms(films,today,now,days) {
  const rankedToday=days.has(today)?moviesOn(films,today,'',now,'',days):[];
  const rankedWeek=moviesOn(films,'','',now,'',days);
  const seen=new Set();
  return [...rankedToday,...rankedWeek].filter(film=>{
    const id=film.lookup??JSON.stringify([film.title,film.year]);
    if(seen.has(id)) return false;
    seen.add(id);
    return true;
  }).slice(0,4);
}
export function consolidate(films) {
  const groups=[], titles=new Map();
  for (const film of films) {
    const key=titleKey(film.title);
    if (!titles.has(key)) titles.set(key,{ids:new Set(),years:new Set()});
    const {ids,years}=titles.get(key), id=imdbId(film);
    if(id) ids.add(id);
    if(film.year) years.add(String(film.year));
  }
  for (const film of films) {
    const id=imdbId(film);
    const main=titleKey(film.title);
    const keys=new Set(namesFor(film).map(titleKey).filter(Boolean));
    const exact=id?groups.find(g=>g.id===id):null;
    const matches=groups.filter(g=>main&&g.keys.has(main)&&sameYear(film.year,g.year)&&(!id||!g.id||id===g.id));
    // Join different labels on a verified ID; do not bind an unresolved title to
    // conflicting released films just because their localized titles coincide.
    const {ids,years}=titles.get(main);
    const safeFallback=ids.size<=1&&years.size<=1;
    const group=exact||(safeFallback&&matches.length===1?matches[0]:null);
    if (!group) {
      groups.push({id,keys,year:film.year,film:{...film,aliases:namesFor(film),scores:{...film.scores},links:{...film.links},sessions:[...(film.sessions??[])]}});
      continue;
    }
    group.id ||= id;
    group.year ||= film.year;
    for (const key of keys) group.keys.add(key);
    group.film.year ||= film.year;
    for (const [field,type] of [['poster_path','poster'],['backdrop_path','backdrop']]) {
      if(!artworkUrl(group.film[field],type)&&artworkUrl(film[field],type)) group.film[field]=film[field];
    }
    group.film.aliases=[...new Set([...group.film.aliases,...namesFor(film)])];
    group.film.sessions.push(...(film.sessions??[]));
    for (const [source,score] of notesFor(film)) if (!scoreValid(group.film.scores[source])) group.film.scores[source]=score;
    if (!scoreValid(group.film.score)&&scoreValid(film.score)) group.film.score=film.score;
    for (const [name,link] of Object.entries(film.links??{})) {
      if (!group.film.links[name]||link?.exact&&!group.film.links[name]?.exact) group.film.links[name]=link;
    }
  }
  return groups.map(({film})=>({...film,score:scoreFrom(film)}));
}
function wordDistance(a,b) {
  const dp=Array.from({length:a.length+1},(_,i)=>[i]);
  for(let j=0;j<=b.length;j++) dp[0][j]=j;
  for(let i=1;i<=a.length;i++) for(let j=1;j<=b.length;j++) {
    dp[i][j]=Math.min(dp[i-1][j]+1,dp[i][j-1]+1,dp[i-1][j-1]+(a[i-1]!==b[j-1]));
    if(i>1&&j>1&&a[i-2]===b[j-1]&&a[i-1]===b[j-2]) dp[i][j]=Math.min(dp[i][j],dp[i-2][j-2]+1);
  }
  return dp[a.length][b.length];
}
export function matchesTitle(film, rawQuery) {
  const query=titleNorm(String(rawQuery??'').slice(0,100));
  if(!query) return true;
  return namesFor(film).some(name=>{
    const normalized=titleNorm(name);
    if(normalized.includes(query)) return true;
    const words=normalized.split(' ');
    return query.split(' ').every(q=>words.some(w=>w.startsWith(q)||
      (q.length>=4&&Math.abs(q.length-w.length)<=(q.length>=8?2:1)&&wordDistance(q,w)<=(q.length>=8?2:1))));
  });
}
export function moviesOn(films, key, cinema, now = new Date(), query='', days=null) {
  return films.filter(film=>matchesTitle(film,query)).map(film => {
    const seen=new Set();
    const sessions=(Array.isArray(film.sessions)?film.sessions:[]).filter(s=>{
      const dt=new Date(s.at);
      if ((cinema&&s.cinema!==cinema)||!Number.isFinite(dt.valueOf())||(now!==null&&dt<now)) return false;
      const day=dayKey(dt);
      if ((key&&day!==key)||(!key&&days&&!days.has(day))) return false;
      const k=JSON.stringify([s.cinema,dt.valueOf(),s.language??'',s.room??'',s.projection_format??'']);
      if(seen.has(k)) return false;
      seen.add(k);
      return true;
    }).sort((a,b)=>Date.parse(a.at)-Date.parse(b.at)||String(a.cinema).localeCompare(String(b.cinema),'ca'));
    return {...film,score:scoreFrom(film),sessions};
  }).filter(film => film.sessions.length)
    .sort((a,b) => Number(rankingSource(b)==='imdb')-Number(rankingSource(a)==='imdb') ||
      (b.score??-1)-(a.score??-1) || a.title.localeCompare(b.title,'ca'));
}
export function soonestSessions(movies) {
  return movies.flatMap(film => film.sessions.map(session => ({...film,sessions:[session]})))
    .sort((a,b) => Date.parse(a.sessions[0].at)-Date.parse(b.sessions[0].at) ||
      a.sessions[0].cinema.localeCompare(b.sessions[0].cinema,'ca'));
}
export function selectionFromURL(url, keys, cinemas) {
  const params = new URL(url).searchParams;
  const day = params.get('dia'), cinema = params.get('cinema') ?? '';
  return {
    day:keys.includes(day) ? day : '',
    week:!keys.includes(day) && params.get('view') === 'week',
    cinema:cinemas.find(name => titleNorm(name) === titleNorm(cinema)) ?? cinema,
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
  if (selection.week) next.searchParams.set('view','week');
  else if (next.searchParams.get('view') === 'week') next.searchParams.delete('view');
  return next;
}
export function filmWeek(film, keys, now=new Date()) {
  return moviesOn([film],'','',now,'',keys)[0]?.sessions??[];
}
export function cinemaSessions(sessions) {
  const map=new Map();
  for (const s of sessions) {
    const day=dayKey(new Date(s.at));
    if(!map.has(s.cinema)) map.set(s.cinema,new Map());
    const dateMap=map.get(s.cinema);
    if(!dateMap.has(day)) dateMap.set(day,[]);
    dateMap.get(day).push(s);
  }
  return [...map.entries()].sort(([a],[b])=>rankCinema(a??'')-rankCinema(b??'')||String(a??'').localeCompare(String(b??''),'ca'));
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
  const now = new Date(), today = dayKey(now), days = rollingDays(now);
  const dayKeys = days.map(dayKey);
  const worker = navigator.serviceWorker;
  let selection = selectionFromURL(location.href,dayKeys,[]);
  let pendingInstall, loading = false, lastRequest = -Infinity, shown;
  const updateURL = () => history.replaceState(null,'',selectionURL(location.href,selection));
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
  const registration = worker?.register('./sw.js',{updateViaCache:'none'}).catch(() => null);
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
  function appendFilmInfo(parent,film,includeNotes=true) {
    if (includeNotes) {
      const score=elem('p');
      const counted=notesFor(film).filter(([source])=>source==='imdb');
      if(counted.length) for (const [source,value] of counted) {
        if(score.childNodes.length) score.append(' · ');
        score.append(elem(source===rankingSource(film)?'strong':'span',sources[source]+' '+formattedScore.format(value)+'/10'));
      }
      else score.textContent='Encara sense nota d’IMDb verificada';
      parent.append(score);
    }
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
      parent.append(list);
    }
  }
  function appendSessions(parent,film,sessions,withDates) {
    for(const [venue,daily] of cinemaSessions(sessions)) {
      const venueSection=elem('section',null,'venue');
      venueSection.append(elem('h4',venue));
      for (const [day,sessions] of daily) {
        if (withDates) venueSection.append(elem('p',upper(longDate.format(dateKey(day))),'session-day'));
        const times=elem('ul',null,'times');
        for (const session of sessions) {
          const line=elem('li');
          const when=elem('time',time.format(new Date(session.at)));
          when.dateTime=session.at;
          const href=bookingLink(session.url);
          const ticket = bookingLink(session.ticket_url);
          if(href && href !== ticket) {
            const link=elem('a');
            link.href=href;
            link.setAttribute('aria-label','Fitxa de '+film.title+' al '+venue+' a les '+when.textContent);
            link.append(when);
            line.append(link);
          } else line.append(when);
          const meta=[session.language,session.projection_format,session.room].filter(Boolean).join(' · ');
          if (meta) line.append(elem('span',meta,'meta'));
          if (ticket) {
            const link = elem('a','Entrades');
            link.href = ticket;
            link.setAttribute('aria-label','Entrades per a '+film.title+' al '+venue+' a les '+when.textContent);
            line.append(link);
          }
          times.append(line);
        }
        venueSection.append(times);
      }
      parent.append(venueSection);
    }
  }
  const detail=el('film-detail');
  el('film-detail-close').addEventListener('click',()=>detail.close());
  function openFilm(film,keys) {
    el('film-detail-title').textContent=film.title+(film.year?' ('+film.year+')':'');
    const contents=el('film-detail-content');
    contents.replaceChildren();
    appendFilmInfo(contents,film);
    const all=filmWeek(film,keys);
    contents.append(elem('h3','Horaris dels pròxims set dies'));
    if(!all.length) contents.append(elem('p','No hi ha sessions futures publicades.'));
    else appendSessions(contents,film,all,true);
    detail.scrollTop=0;
    detail.showModal();
  }
  function render(data) {
    const {films,cinemas={},unavailable={},coverage={}} = data;
    const uniqueFilms=consolidate(films);
    const before = dayKey(new Date(data.before));
    const since = dayKey(new Date(Number.isFinite(Date.parse(data.start))?data.start:data.as_of));
    const entries = new Set([...Object.keys(cinemas),...Object.keys(unavailable)]);
    for (const film of films) for (const session of (film.sessions??[])) if (session.cinema) entries.add(session.cinema);
    for (const name of mandatory) if (![...entries].some(n => rankCinema(n)===rankCinema(name))) entries.add(name);
    const names = [...entries].sort((a,b) => rankCinema(a)-rankCinema(b)||a.localeCompare(b,'ca'));
    el('cinema').replaceChildren(new Option('Tots els cinemes',''));
    el('venues').replaceChildren();
    selection = selectionFromURL(location.href,dayKeys,names);
    el('search').value = selection.query;
    el('order').value = selection.order;
    for (const name of names) {
      const option = elem('option',name+(rankCinema(name)<2?' · prioritari':''));
      option.value=name;
      el('cinema').append(option);
      const count = cinemas[name];
      const last = coverage[name]?.last_published_day;
      const message = unavailable[name] ? 'Horaris no verificats: '+unavailable[name] : Number.isInteger(count)&&count>0 ? count+' sessions verificades en l’actualització' : 'Cap horari confirmat';
      const published = /^\d{4}-\d{2}-\d{2}$/.test(last) ? ' · Fins al '+shortDate.format(dateKey(last)) : '';
      el('venues').append(elem('li',name+' · '+message+published));
    }
    el('cinema').value = names.includes(selection.cinema) ? selection.cinema : '';
    const availableDays=new Set(days.map(dayKey).filter(key=>key>=since&&key<before));
    const filmLookup=new Map(uniqueFilms.map((film,id)=>[id,film]));
    const allFilms=uniqueFilms.map((film,id)=>({...film,lookup:id}));
    const spotlight=featuredFilms(allFilms,today,now,availableDays);
    const coverDefault=el('cover-default'), coverFeature=el('cover-feature'), strip=el('featured-strip');
    let activeFeature=0;
    strip.replaceChildren();
    strip.hidden=true;
    coverFeature.removeAttribute('src');
    coverFeature.hidden=true;
    coverDefault.hidden=false;
    el('front-title').textContent='En cartellera';
    el('front-title').style.removeProperty('--title-scale');
    el('feature-label').textContent='Barcelona · Cinema en pantalla gran';
    el('open-programme').hidden=false;
    const feature=el('open-feature');
    feature.hidden=true;
    feature.onclick=null;
    function selectFeature(index) {
      activeFeature=index;
      const film=spotlight[index], source=artworkUrl(film.backdrop_path,'backdrop'), request=++coverRequest;
      coverFeature.hidden=true;
      coverDefault.hidden=false;
      if(source) {
        const image=new Image();
        image.referrerPolicy='no-referrer';
        image.onload=()=>{
          if(request!==coverRequest) return;
          coverFeature.referrerPolicy='no-referrer';
          coverFeature.src=source;
          coverFeature.hidden=false;
          coverDefault.hidden=true;
        };
        image.src=source;
      }
      const title=el('front-title');
      title.textContent=film.title;
      title.style.setProperty('--title-scale',String(Math.max(4.1,Math.min(31,230/(Array.from(film.title).length+1)))));
      const cinemaCount=new Set(film.sessions.map(s=>s.cinema)).size;
      el('feature-label').textContent='Destacada · '+(index+1)+' / '+spotlight.length+' · '+cinemaCount+' '+(cinemaCount===1?'cinema':'cinemes');
      for(const [i,child] of Array.from(strip.children).entries()) child.setAttribute('aria-pressed',String(i===index));
    }
    function posterTile(film,small=false) {
      const tile=elem('span',null,'poster-tile'+(small?' poster-tile-small':''));
      tile.setAttribute('aria-hidden','true');
      tile.append(elem('span',small?film.title.slice(0,1):film.title,'poster-type'));
      const source=artworkUrl(film.poster_path);
      if(source) {
        const image=elem('img');
        image.alt='';
        image.decoding='async';
        image.loading='lazy';
        image.referrerPolicy='no-referrer';
        image.addEventListener('error',()=>image.remove(),{once:true});
        image.src=source;
        tile.append(image);
      }
      return tile;
    }
    if(spotlight.length) {
      for(const [index,film] of spotlight.entries()) {
        const trigger=elem('button',null,'featured-pick');
        trigger.type='button';
        trigger.append(posterTile(film,true),elem('span',film.title,'featured-name'));
        trigger.addEventListener('click',()=>selectFeature(index));
        strip.append(trigger);
      }
      strip.hidden=spotlight.length<2;
      selectFeature(0);
      el('open-programme').hidden=true;
      feature.hidden=false;
      feature.onclick=()=>openFilm(filmLookup.get(spotlight[activeFeature].lookup),availableDays);
    }
    const show = () => {
      const picked = selection.day || (selection.week ? '' : today);
      for (const child of el('days').children) child.setAttribute('aria-pressed',String(child.dataset.key===picked));
      el('selected').textContent=picked?upper(longDate.format(dateKey(picked))):'Pròxims set dies';
      el('films').replaceChildren();
      const covered = picked?availableDays.has(picked):availableDays.size>0;
      const cinema = el('cinema').value;
      const query=el('search').value.trim();
      const movies = covered?moviesOn(allFilms,picked,cinema,new Date(),query,availableDays):[];
      const matches = selection.order==='aviat' ? soonestSessions(movies) : movies;
      el('matches').textContent = matches.length
        ? matches.length+(selection.order==='aviat' ? (matches.length===1?' sessió pendent':' sessions pendents')
          : (matches.length===1?' pel·lícula amb sessions publicades':' pel·lícules amb sessions publicades'))
        : !covered ? 'L’última actualització no cobreix aquest dia.'
        : query ? 'Cap pel·lícula amb aquest títol i aquests filtres.'
        : unavailable[cinema] ? 'No hem pogut verificar els horaris d’aquest cinema.'
        : 'No hi ha sessions pendents confirmades per a aquesta selecció.';
      for (const film of matches) {
        const card=elem('article',null,'card');
        const heading=elem('h3');
        const trigger=elem('button',null,'film-title gallery-trigger');
        trigger.type='button';
        trigger.setAttribute('aria-haspopup','dialog');
        trigger.title='Veure tots els horaris dels pròxims set dies';
        trigger.addEventListener('click',()=>openFilm(filmLookup.get(film.lookup),availableDays));
        trigger.append(posterTile(film),elem('span',film.title+(film.year?' ('+film.year+')':''),'gallery-title'));
        heading.append(trigger);
        card.append(heading);
        if(film.score!==null) {
          const rating=elem('p',null,'gallery-rating');
          rating.append(elem('strong','IMDb '+formattedScore.format(film.score)),elem('span',' / 10'));
          card.append(rating);
        }
        const next=film.sessions[0];
        const stamp=new Date(next.at), when=elem('time',(!picked?shortDay.format(stamp)+' ':'')+time.format(stamp));
        when.dateTime=next.at;
        const upcoming=elem('p',null,'gallery-session');
        upcoming.append(elem('span',next.cinema,'gallery-venue'),when);
        if(film.sessions.length>1) {
          const more=elem('span','+'+(film.sessions.length-1),'session-count');
          more.setAttribute('aria-label',(film.sessions.length-1)+' sessions més');
          upcoming.append(more);
        }
        card.append(upcoming);
        el('films').append(card);
      }
    };
    el('days').replaceChildren();
    for (const {key,day,today:isToday} of dateChoices(now)) {
      const chip=elem('button',day?null:'7 dies',day?'day':'day week-chip');
      chip.type='button';
      chip.dataset.key=key;
      chip.setAttribute('aria-label',day?longDate.format(day)+(isToday?', avui':''):'Tots els pròxims set dies');
      if(day) chip.append(elem('span',isToday?'Avui':shortDay.format(day).replace(/\.$/,'')),elem('b',formatter({day:'numeric'}).format(day)));
      chip.addEventListener('click',() => {
        selection.day=key;
        selection.week=!key;
        updateURL();
        show();
      });
      el('days').append(chip);
    }
    shown = show;
    el('filters').hidden=false;
    el('coverage').hidden=false;
    show();
  }
  let coverRequest=0;
  async function load() {
    if (loading || Date.now()-lastRequest < refreshInterval) return;
    if (Number.isFinite(lastRequest)) registration?.then(value => value?.update().catch(() => {}));
    lastRequest = Date.now();
    loading = true;
    try {
      const response=await fetch('./guide.json',{cache:'no-store',signal:AbortSignal.timeout(19000)});
      if (!response.ok) throw new Error('Sense guia');
      const firstSnapshot = !worker?.controller && 'caches' in window ? response.clone() : null;
      const data=await response.json();
      if (!valid(data)) throw new Error('Dades no vàlides');
      coverRequest++;
      render(data);
      if (firstSnapshot) caches.open(snapshot).then(async cache => {
        const url = new URL('./guide.json',location.href).href;
        if (!await cache.match(url)) await cache.put(url,firstSnapshot);
      }).catch(() => {});
      const asOf = new Date(data.as_of), cached = response.headers.get('X-Butaca-Cached')==='1';
      const source=response.headers.get('X-Butaca-Source');
      const missingCore=priorityWarnings(data.cinemas??{}, data.unavailable??{});
      const feedback=guideStatus({asOf,today,cached,source,missingCore});
      status(feedback.message,feedback.warning);
    } catch {
      status(shown ? 'No s’ha pogut actualitzar la cartellera. Mostrem l’última còpia disponible.'
        : 'No podem carregar la cartellera ara mateix. Torna-ho a provar quan tinguis connexió.',true);
    } finally {
      loading = false;
    }
  }
  for (const [id,event,key] of [['cinema','change','cinema'],['search','input','query'],['order','change','order']]) {
    el(id).addEventListener(event,() => {
      const value = el(id).value;
      if (key === 'query' && value.trim() && !selection.query.trim()) {
        selection.day = '';
        selection.week = true;
      }
      selection[key] = value;
      updateURL();
      shown?.();
    });
  }
  document.querySelector('.opening-nav a[href="#coverage"]')?.addEventListener('click',()=>{el('coverage').open=true;});
  function foreground() {
    if (document.hidden) return;
    checkDate();
    shown?.();
    load();
  }
  document.addEventListener('visibilitychange',foreground);
  window.addEventListener('focus',foreground);
  window.addEventListener('pageshow',foreground);
  window.addEventListener('popstate',() => {
    selection = selectionFromURL(location.href,dayKeys,Array.from(el('cinema').options, option => option.value));
    el('cinema').value = selection.cinema;
    el('search').value = selection.query;
    el('order').value = selection.order;
    shown?.();
  });
  foreground();
}
if (typeof document!=='undefined') boot();
