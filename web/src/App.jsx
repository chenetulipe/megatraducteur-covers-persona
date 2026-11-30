import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import Player from './Player.jsx'
import * as audio from './audio.js'
import * as I from './icons.jsx'

/* ---------- Outils ---------- */
async function api(path, opts = {}) {
  const r = await fetch('/api' + path, opts)
  if (!r.ok) {
    const body = await r.json().catch(() => ({}))
    throw new Error(body.detail || `Erreur ${r.status}`)
  }
  return r.json()
}
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0)
const dur = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : '')

function storage(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback } catch { return fallback }
}
function store(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* rien */ }
}

const GAME_ORDER = ['P5R', 'P4G', 'P3R', 'P3P', 'P4AU', 'P5T', 'P5S']
const MODES = [
  { id: 'Remplacer', label: 'Remplace', title: 'La cover joue à la place de la musique du jeu. Si plusieurs covers remplacent la même musique, le jeu tire au hasard entre elles (sans l’originale).' },
  { id: 'Aleatoire', label: 'Aléatoire', title: 'Le jeu tire au hasard entre la cover et l\'originale' },
  { id: 'Desactivee', label: 'Désactivée', title: 'Musique d\'origine' },
]

let audioVersion = 0
audio.subscribe(() => { audioVersion++ })
const useAudio = () => useSyncExternalStore(audio.subscribe, () => audioVersion)

/* ---------- Contrôle segmenté avec indicateur glissant ---------- */
function Segmented({ items, value, onChange, small }) {
  const wrap = useRef(null)
  const [pill, setPill] = useState(null)
  useLayoutEffect(() => {
    const el = wrap.current?.querySelector(`[data-id="${value}"]`)
    if (el) setPill({ left: el.offsetLeft, width: el.offsetWidth })
  }, [value])
  return (
    <div className={`segmented ${small ? 'seg-sm' : ''}`} role="radiogroup" ref={wrap}>
      {pill && <span className="seg-pill" style={{ transform: `translateX(${pill.left}px)`, width: pill.width }} />}
      {items.map((f) => (
        <button key={f.id} data-id={f.id} role="radio" aria-checked={value === f.id} title={f.title}
          className={value === f.id ? 'is-on' : ''} onClick={() => onChange(f.id)}>
          {f.label}
        </button>
      ))}
    </div>
  )
}

/* ---------- Ligne d'une cover ---------- */
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
const allBuilt = (c) => Object.values(c.games).every((g) => g.built)

function CoverRow({ c, game, games, playing, busy, act }) {
  const [over, setOver] = useState(false)
  const g = c.games[game]
  const status = busy ? 'busy' : g.built ? 'ok' : c.source ? 'src' : 'todo'
  const others = Object.keys(c.games).filter((x) => x !== game)
  const loop = c.loop_used
  const wholeLoop = loop && loop[0] < 0.5 && c.duration && loop[1] > c.duration - 0.5
  return (
    <div role="row" className={`row cover-row ${over ? 'is-over' : ''} ${playing ? 'is-playing' : ''}`}
      onDragOver={(e) => { e.preventDefault(); if (!over) setOver(true) }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false) }}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files[0]; if (f) act.upload(c, f) }}>
      <span className="c-vo">
        <button className={`play play-vf ${playing ? 'is-on' : ''}`} disabled={!g.built}
          onClick={() => act.play(c, game)} aria-label={`Écouter ${c.title}`}
          title={g.built ? 'Écouter la version du jeu' : 'Pas encore d\'audio'}>
          {playing ? <I.Bars /> : <I.Play size={12} />}
        </button>
      </span>
      <span className="c-cover">
        <b title={c.title}>{c.title}{others.map((x) => <span key={x} className="tag tag-sm" title={`Aussi dans ${games[x]}`}>{x}</span>)}</b>
        <small title={g.targets.length ? `ID ${g.targets.join(', ')}` : ''}>
          remplace {g.targets.length ? (g.target_names?.length ? g.target_names.join(', ') : `la piste ${g.targets.join(', ')}`) : 'la bande-son de l’opening'}
          {c.duration ? ` · ${mmss(c.duration)}` : ''}
        </small>
        {(g.movies || []).map((m) => (
          <small key={m.path} className="c-meta">
            {m.built ? (
              <button className="link-sm" onClick={() => act.movie(c, game, m)} title="Écouter la bande-son de la vidéo refaite">
                <I.Film size={12} /> {m.path.split('/').pop()}
              </button>
            ) : <span><I.Film size={12} /> {m.path.split('/').pop()} (pas encore faite)</span>}
            {m.result && (
              <span className={m.result.confidence != null && m.result.confidence < 0.35 ? 'warn' : ''}
                title={m.result.confidence != null ? `Calage trouvé tout seul (confiance ${Math.round(m.result.confidence * 100)} %). Modifie la cover pour le forcer.` : 'Calage choisi à la main'}>
                calée à {m.result.offset >= 0 ? '+' : ''}{String(m.result.offset).replace('.', ',')} s{m.result.confidence != null && m.result.confidence < 0.35 ? ' (à vérifier)' : ''}
              </span>
            )}
          </small>
        ))}
        {g.music_built && (
          <small className="c-meta">
            {loop ? (
              <button className="link-sm" onClick={() => act.junction(c, game)} title="Écouter le passage où la musique se répète">
                <I.Loop size={12} /> {wholeLoop ? 'boucle sur toute la chanson' : `boucle ${mmss(loop[0])} → ${mmss(loop[1])}`}
              </button>
            ) : <span>sans boucle</span>}
            {g.target_lufs != null && (
              <span title={g.measured ? `Volume calé sur la musique d'origine (${g.target_lufs} LUFS)` : `Musique d'origine illisible : volume de référence du jeu (${g.target_lufs} LUFS)`}>
                <I.Volume size={12} /> {g.measured ? 'volume de l\'original' : 'volume de référence'}
              </span>
            )}
          </small>
        )}
      </span>
      <span className="c-src">
        {busy ? (
          <span className="converting"><span className="spin" /> {busy}</span>
        ) : c.source ? (
          <span className="vf-on">
            <span className="file" title={c.source}><I.Note /> {c.source}</span>
            <span className="row-tools">
              <button className="icon-btn" onClick={() => act.reveal(c)} title="Afficher dans l'Explorateur" aria-label="Afficher le fichier"><I.Folder /></button>
              <button className="icon-btn" onClick={() => act.pick(c)} title="Remplacer par un autre fichier" aria-label="Remplacer"><I.Replace /></button>
            </span>
          </span>
        ) : (
          <button className="drop" onClick={() => act.pick(c)} title="Choisir un fichier audio (ou le glisser sur la ligne)"><I.Upload /> Déposer un fichier</button>
        )}
      </span>
      <span className="c-mode">
        <Segmented small items={MODES} value={g.user_mode || g.mode} onChange={(m) => act.mode(c, game, m)} />
      </span>
      <span className="c-status">
        {status === 'ok' && <span className="badge badge-ok">Prête</span>}
        {status === 'src' && <span className="badge badge-sg">À convertir</span>}
        {status === 'todo' && <span className="badge">Pas d'audio</span>}
        {status === 'busy' && <span className="badge badge-vf">En cours</span>}
      </span>
      <span className="c-dl row-tools">
        <button className="icon-btn" onClick={() => act.edit(c)} title="Modifier" aria-label={`Modifier ${c.title}`}><I.Edit /></button>
        <button className="icon-btn danger" onClick={() => act.remove(c)} title="Supprimer" aria-label={`Supprimer ${c.title}`}><I.Trash /></button>
      </span>
    </div>
  )
}

/* ---------- Fenêtre générique ---------- */
function Dialog({ title, onClose, children, wide }) {
  const [leaving, setLeaving] = useState(false)
  const close = useCallback(() => { setLeaving(true); setTimeout(onClose, 140) }, [onClose])
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && close()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [close])
  return (
    <div className={`backdrop ${leaving ? 'is-leaving' : ''}`} onMouseDown={close}>
      <section className={`dialog ${wide ? 'dialog-wide' : ''}`} role="dialog" aria-label={title} onMouseDown={(e) => e.stopPropagation()}>
        <div className="dialog-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={close} aria-label="Fermer"><I.Close /></button>
        </div>
        {children(close)}
      </section>
    </div>
  )
}

/* ---------- Ajouter / modifier une cover ---------- */
function CoverDialog({ game, games, cover, onClose, onSaved, onListen }) {
  const editing = !!cover
  const [title, setTitle] = useState(cover?.title || '')
  // { P3R: [{cue_id, name}], P3P: [...] }
  const [picked, setPicked] = useState(() => {
    if (!cover) return { [game]: [] }
    const out = {}
    for (const [g, v] of Object.entries(cover.games)) out[g] = v.targets.map((id, i) => ({ cue_id: id, name: v.target_names?.[i] || `Piste ${id}` }))
    return out
  })
  const [moviesPicked, setMoviesPicked] = useState(() => {
    const out = {}
    for (const [g, v] of Object.entries(cover?.games || {})) out[g] = (v.movies || []).map((m) => ({ path: m.path, offset: m.offset ?? null }))
    return out
  })
  const [movies, setMovies] = useState(null)
  const [tab, setTab] = useState(cover ? (cover.games[game] ? game : Object.keys(cover.games)[0]) : game)
  const [loop, setLoop] = useState(cover?.loop || '')
  const [desc, setDesc] = useState(cover?.description || '')
  const [music, setMusic] = useState(null)
  const [q, setQ] = useState('')
  const [manual, setManual] = useState('')
  const [matches, setMatches] = useState({})
  const [err, setErr] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => { setMusic(null); setQ(''); api(`/music/${tab}`).then(setMusic).catch(() => setMusic([])) }, [tab])
  useEffect(() => { setMovies(null); api(`/movies/${tab}`).then(setMovies).catch(() => setMovies([])) }, [tab])
  const toggleMovie = (g, m) => setMoviesPicked((p) => {
    const cur = p[g] || []
    return { ...p, [g]: cur.some((x) => x.path === m.path) ? cur.filter((x) => x.path !== m.path) : [...cur, { path: m.path, offset: null }] }
  })
  const setOffset = (g, path, v) => setMoviesPicked((p) => ({ ...p, [g]: (p[g] || []).map((x) => (x.path === path ? { ...x, offset: v } : x)) }))
  const found = useMemo(() => {
    if (!music) return []
    const s = q.trim().toLowerCase()
    return music.filter((t) => !s || t.name.toLowerCase().includes(s) || String(t.cue_id) === s
      || (t.category || '').toLowerCase().includes(s) || (t.tags || []).some((x) => x.toLowerCase().includes(s))).slice(0, 80)
  }, [music, q])

  // La même musique dans les autres jeux : proposée en un clic
  const names = Object.values(picked).flat().map((t) => t.name).join('|')
  useEffect(() => {
    const list = [...new Set(names.split('|').filter(Boolean))]
    Promise.all(list.map((n) => api(`/music-match?name=${encodeURIComponent(n)}`).catch(() => ({}))))
      .then((rs) => {
        const out = {}
        for (const r of rs) for (const [g, ts] of Object.entries(r)) for (const t of ts) {
          if ((picked[g] || []).some((x) => x.cue_id === t.cue_id)) continue
          ;(out[g] ||= []).some((x) => x.cue_id === t.cue_id) || out[g].push(t)
        }
        setMatches(out)
      })
  }, [names]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (g, t) => setPicked((p) => {
    const cur = p[g] || []
    const next = cur.some((x) => x.cue_id === t.cue_id) ? cur.filter((x) => x.cue_id !== t.cue_id) : [...cur, { cue_id: t.cue_id, name: t.name }]
    return { ...p, [g]: next }
  })
  const removeGame = (g) => {
    setPicked((p) => { const n = { ...p }; delete n[g]; return n })
    setMoviesPicked((p) => { const n = { ...p }; delete n[g]; return n })
  }
  const chosen = GAME_ORDER.filter((g) => (picked[g] || []).length || (moviesPicked[g] || []).length)

  const save = async (close) => {
    setErr(''); setSaving(true)
    const gamesBody = Object.fromEntries(chosen.map((g) => {
      const ts = picked[g] || []
      const ms = (moviesPicked[g] || []).map((m) => ({ path: m.path, offset: m.offset === '' || m.offset == null ? null : +String(m.offset).replace(',', '.') }))
      return [g, { targets: ts.map((t) => t.cue_id), target_names: ts.map((t) => t.name), movies: ms }]
    }))
    const body = { title, games: gamesBody, loop, description: desc }
    try {
      const res = editing ? await api(`/covers/${cover.key}`, json('PATCH', body)) : await api('/covers', json('POST', body))
      onSaved(res, !editing); close()
    } catch (e) { setErr(e.message) }
    setSaving(false)
  }

  return (
    <Dialog title={editing ? `Modifier « ${cover.title} »` : 'Ajouter une cover'} onClose={onClose} wide>
      {(close) => (<>
        <div className="field">
          <label htmlFor="c-title">Nom de la cover</label>
          <div className="field-row"><input id="c-title" autoFocus={!editing} value={title} placeholder="Last Surprise" onChange={(e) => setTitle(e.target.value)} /></div>
        </div>

        <div className="field">
          <label>Musiques et openings remplacés, jeu par jeu</label>
          <div className="game-tabs" role="tablist">
            {GAME_ORDER.map((g) => {
              const n = (picked[g] || []).length + (moviesPicked[g] || []).length
              return (
                <button key={g} role="tab" aria-selected={tab === g} className={`game-tab ${tab === g ? 'is-on' : ''} ${n ? 'has' : ''}`} onClick={() => setTab(g)}>
                  {games[g]} {n > 0 && <span className="count">{n}</span>}
                </button>
              )
            })}
          </div>

          {(picked[tab] || []).length > 0 && (
            <div className="chips">
              {picked[tab].map((t) => (
                <button key={t.cue_id} className="chip" onClick={() => toggle(tab, t)} title="Retirer">{t.name} <small>{t.cue_id}</small> <I.Close size={11} /></button>
              ))}
              <button className="link small" onClick={() => removeGame(tab)}>Retirer ce jeu</button>
            </div>
          )}
          {!(picked[tab] || []).length && (moviesPicked[tab] || []).length > 0 && (
            <div className="chips"><button className="link small" onClick={() => removeGame(tab)}>Retirer ce jeu</button></div>
          )}

          {Object.keys(matches).length > 0 && (
            <div className="suggest-games">
              <span>La même musique existe aussi dans :</span>
              {Object.entries(matches).map(([g, ts]) => ts.map((t) => (
                <button key={g + t.cue_id} className="chip chip-add" onClick={() => toggle(g, t)}>
                  <I.Plus size={11} /> {games[g]} · {t.name}
                </button>
              )))}
            </div>
          )}

          {music === null ? <p className="help"><span className="spin" /> Chargement de la liste…</p> : music.length ? (<>
            <label className="search search-wide">
              <I.Search />
              <input type="search" placeholder={`Chercher une musique de ${games[tab]} (nom, lieu, ID…)`} value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            <div className="music-list" role="listbox">
              {found.map((t) => {
                const on = (picked[tab] || []).some((x) => x.cue_id === t.cue_id)
                return (
                  <button key={t.cue_id} role="option" aria-selected={on} className={`music ${on ? 'is-on' : ''}`} onClick={() => toggle(tab, t)}>
                    <span className="music-check">{on && <I.Check size={12} />}</span>
                    <span className="music-name">{t.name}</span>
                    <span className="music-cat">{[t.category, ...(t.tags || [])].filter(Boolean).join(' · ')}</span>
                    <span className="music-id">{t.cue_id}</span>
                  </button>
                )
              })}
              {found.length === 0 && <p className="empty">Rien trouvé.</p>}
            </div>
          </>) : (<>
            <p className="help">La liste des musiques vient de BGME Framework, qui n'est pas installé dans Reloaded-II. Tu peux entrer l'ID à la main.</p>
            <div className="field-row">
              <input value={manual} placeholder="ID de la musique (ex. 471)" onChange={(e) => setManual(e.target.value.replace(/\D/g, ''))} />
              <button className="btn" disabled={!manual} onClick={() => { toggle(tab, { cue_id: +manual, name: `Piste ${manual}` }); setManual('') }}>Ajouter</button>
            </div>
          </>)}
        </div>

        <div className="field">
          <label>Opening (vidéo) de {games[tab]} <span className="muted">(facultatif)</span></label>
          {tab === 'P5T' || tab === 'P5S' || tab === 'P4AU' ? (
            <p className="help">Les vidéos de {tab} ne sont pas encore prises en charge.</p>
          ) : movies === null ? <p className="help"><span className="spin" /> Lecture des vidéos du jeu…</p> : movies.length === 0 ? (
            <p className="help">Vidéos introuvables : le jeu doit être ajouté dans Reloaded-II.</p>
          ) : (<>
            <p className="help">La bande-son de la vidéo est remplacée par la cover, calée toute seule sur la chanson d'origine. L'image n'est pas touchée. ▶ fait écouter la bande-son d'origine pour trouver l'opening.</p>
            <div className="music-list movie-list" role="listbox">
              {movies.map((m) => {
                const sel = (moviesPicked[tab] || []).find((x) => x.path === m.path)
                return (
                  <div key={m.path} className={`music movie ${sel ? 'is-on' : ''}`}>
                    <button className="music-check" onClick={() => toggleMovie(tab, m)} aria-label={`Choisir ${m.name}`}>{sel && <I.Check size={12} />}</button>
                    <button className="play play-sm" onClick={() => onListen(`/api/movies/${tab}/original?path=${encodeURIComponent(m.path)}`, `${m.name} (original)`)} aria-label={`Écouter ${m.name}`}><I.Play size={10} /></button>
                    <span className="music-name" onClick={() => toggleMovie(tab, m)}>{m.name} {m.known && <span className="tag tag-sm">opening</span>}</span>
                    <span className="music-cat">{mmss(m.duration)} · {m.audio.length ? `${m.audio[0].channels === 6 ? '5.1' : 'stéréo'}${m.audio.length > 1 ? `, ${m.audio.length} pistes` : ''}` : 'sans son'}</span>
                    {sel ? (
                      <input className="offset" value={sel.offset ?? ''} placeholder="calage auto" title="Décalage de la cover en secondes (vide : trouvé tout seul)"
                        onChange={(e) => setOffset(tab, m.path, e.target.value)} />
                    ) : <span />}
                  </div>
                )
              })}
            </div>
          </>)}
        </div>

        <div className="field-grid">
          <div className="field">
            <label htmlFor="c-loop">Boucle <span className="muted">(facultatif)</span></label>
            <div className="field-row"><input id="c-loop" value={loop} placeholder="automatique" onChange={(e) => setLoop(e.target.value)} /></div>
            <p className="help">Vide : trouvée toute seule. Sinon début-fin, ex. <code>0:12-2:45</code>, ou <code>non</code>.</p>
          </div>
          <div className="field">
            <label htmlFor="c-desc">Description dans Reloaded-II <span className="muted">(facultatif)</span></label>
            <div className="field-row"><input id="c-desc" value={desc} placeholder={`Cover FR de ${title || '…'}.`} onChange={(e) => setDesc(e.target.value)} /></div>
          </div>
        </div>

        {err && <p className="rl-msg">{err}</p>}
        <div className="dialog-actions">
          <span className="muted small">{!title.trim() ? 'Donne un nom à la cover' : !chosen.length ? 'Choisis au moins une musique ou une vidéo' : `Dans : ${chosen.join(', ')}`}</span>
          <button className="btn" onClick={close}>Annuler</button>
          <button className="btn btn-primary" onClick={() => save(close)} disabled={saving || !title.trim() || !chosen.length}>
            {saving ? <span className="spin light" /> : null} {editing ? 'Enregistrer' : 'Ajouter'}
          </button>
        </div>
      </>)}
    </Dialog>
  )
}

/* ---------- Reloaded-II ---------- */
export function reloadedSteps(r) {
  return [
    { ok: r.installed, label: 'Reloaded-II trouvé', todo: 'Installe Reloaded-II, ou indique son dossier ci-dessous.', action: 'install' },
    { ok: r.linked, label: 'Mod relié à Reloaded-II', todo: 'Clique sur « Relier ».', action: 'link' },
  ]
}
const gameReady = (g) => g && g.added && !g.missing?.length && g.enabled
const NAMES = { 'BGME.Framework': 'BGME Framework', 'BGME.Framework.P3R': 'BGME Framework P3R', 'BGME.Framework.API': 'BGME Framework API', 'Ryo.Reloaded': 'Ryo Framework', 'reloaded.universal.redirector': 'Universal Redirector', 'UnrealEssentials': 'Unreal Essentials' }

function Reloaded({ state, games, onChange }) {
  const r = state.reloaded || {}
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState(null)
  const run = async (what, extra) => {
    setBusy(what + (extra || '')); setMsg(null)
    try {
      if (what === 'install') await api('/reloaded/install', { method: 'POST' })
      if (what === 'link') onChange(await api('/reloaded/link', { method: 'POST' }))
      if (what === 'enable') {
        const res = await api('/reloaded/enable', json('POST', { game: extra }))
        onChange(res)
        const added = (res.installed_mods || []).map((m) => NAMES[m] || m)
        setMsg({ ok: true, text: `${games[extra]} : mod activé${added.length ? `. Installé : ${added.join(', ')}` : ''}.` })
      }
      if (what === 'dir') { await api('/config', json('POST', { reloaded_dir: extra })); onChange(null) }
    } catch (e) { setMsg({ ok: false, text: e.message }) }
    setBusy('')
  }
  const pick = async () => {
    const { path } = await api('/browse', json('POST', { start: r.root || '' }))
    if (path) run('dir', path)
  }
  const steps = reloadedSteps(r)
  return (
    <div className="reloaded">
      <ol className="rl-steps">
        {steps.map((st, k) => {
          const blocked = steps.slice(0, k).some((x) => !x.ok)
          return (
            <li key={st.label} className={st.ok ? 'is-ok' : blocked ? 'is-wait' : 'is-todo'}>
              <span className="rl-dot">{st.ok ? <I.Check size={12} /> : k + 1}</span>
              <span className="rl-text">
                <b>{st.label}</b>
                {!st.ok && !blocked && <small>{st.todo}</small>}
              </span>
              {!st.ok && !blocked && st.action && (
                <button className="btn btn-sm btn-primary" onClick={() => run(st.action)} disabled={!!busy}>
                  {busy === st.action ? <span className="spin light" /> : st.action === 'link' ? 'Relier' : 'Installer Reloaded-II'}
                </button>
              )}
            </li>
          )
        })}
      </ol>

      {r.installed && (
        <div className="game-checks">
          {GAME_ORDER.map((id) => {
            const g = r.games?.[id] || {}
            const miss = (g.missing || []).map((m) => NAMES[m] || m)
            const todo = !g.added ? `Ajoute ${games[id]} dans Reloaded-II (bouton « + ») : il apparaîtra ici tout seul.`
              : miss.length ? `À installer : ${miss.join(', ')}. Un clic s'en occupe.`
                : !g.enabled ? 'Mod pas encore activé pour ce jeu.' : ''
            const doing = busy === 'enable' + id
            return (
              <div key={id} className={`game-check ${gameReady(g) ? 'is-ok' : ''}`}>
                <span className="rl-dot">{gameReady(g) ? <I.Check size={12} /> : <I.Minus size={12} />}</span>
                <span className="rl-text">
                  <b>{games[id]}</b>
                  <small>{doing ? 'Téléchargement et activation…' : gameReady(g) ? 'Tout est installé, mod activé' : todo}</small>
                </span>
                {g.added && !gameReady(g) && (
                  <button className="btn btn-sm btn-primary" onClick={() => run('enable', id)} disabled={!!busy}>
                    {doing ? <span className="spin light" /> : miss.length ? 'Installer et activer' : 'Activer'}
                  </button>
                )}
              </div>
            )
          })}
        </div>
      )}
      {r.running && <p className="notice">Reloaded-II est ouvert : après un clic ici, ferme-le et rouvre-le pour qu'il voie les changements.</p>}
      {msg && <p className={msg.ok ? 'rl-done' : 'rl-msg'}>{msg.text}</p>}

      <div className="field">
        <label>Dossier de Reloaded-II</label>
        <div className="field-row">
          <code className="rl-path" title={r.root}>{r.root || 'Introuvable'}</code>
          <button className="btn" onClick={pick} disabled={!!busy}><I.Folder /> Changer</button>
          {r.manual && <button className="btn" onClick={() => run('dir', '')} disabled={!!busy}>Automatique</button>}
        </div>
        <p className="help">
          {r.manual ? 'Choisi à la main.' : 'Trouvé automatiquement.'} Le dossier à choisir est celui qui contient <code>Reloaded-II.exe</code>.
        </p>
      </div>

      <details className="rl-why">
        <summary>Pourquoi le mod apparaît à deux endroits ?</summary>
        <p>
          C'est un seul et même dossier. Le mod est rangé dans l'outil (<code>{r.mod}</code>), et Reloaded-II y accède
          par un raccourci (une « jonction » Windows) placé dans son dossier <code>Mods</code>. Tout ce que tu changes dans
          l'outil est donc vu tout de suite par Reloaded-II, sans copie. Les réglages Remplace / Aléatoire / Désactivée
          s'appliquent même pendant que le jeu tourne.
        </p>
      </details>
    </div>
  )
}

function Updates({ version, update, onCheck, onInstall }) {
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState(false)
  const check = async () => { setBusy(true); await onCheck().catch(() => {}); setBusy(false); setChecked(true) }
  let status = null
  if (update?.available) {
    status = (<>
      <span className="rl-warn">Version {update.latest} disponible</span>
      <button className="btn btn-sm btn-primary" onClick={onInstall}><I.Download /> Installer</button>
    </>)
  } else if (checked && update?.error) {
    status = <span className="rl-warn">Impossible de vérifier pour l'instant (connexion internet, ou aucune version publiée).</span>
  } else if (checked) {
    status = <span className="rl-ok"><I.Check size={13} /> Tu as la dernière version</span>
  }
  return (
    <div className="updates">
      <div className="rl-line">
        <span>Version installée : <b>{version}</b></span>
        <button className="btn btn-sm" onClick={check} disabled={busy}>{busy ? <span className="spin" /> : null} Vérifier les mises à jour</button>
      </div>
      {status && <div className="rl-line">{status}</div>}
      <p className="help">L'installation garde les covers, les fichiers audio et le mod.</p>
    </div>
  )
}

function Settings({ state, onClose, onReloaded, update, onCheckUpdate, onInstallUpdate }) {
  return (
    <Dialog title="Réglages" onClose={onClose}>
      {() => (<>
        <h3>Mod et Reloaded-II</h3>
        <Reloaded state={state} games={state.games} onChange={onReloaded} />
        <h3>Mises à jour</h3>
        <Updates version={state.version} update={update} onCheck={onCheckUpdate} onInstall={onInstallUpdate} />
        <h3>Outils</h3>
        <p className="tools">
          {Object.entries(state.tools).map(([name, ok]) => (
            <span key={name} className={ok ? 'ok' : 'ko'}>{ok ? <I.Check size={12} /> : <I.Close size={12} />} {name}</span>
          ))}
        </p>
        {!state.tools.dotnet && <p className="help">Sans le SDK .NET, la DLL du mod ne peut pas être recompilée : relance <code>start.bat</code>.</p>}
      </>)}
    </Dialog>
  )
}

/* ---------- Export du mod ---------- */
function Publish({ state, onClose }) {
  const [mod, setMod] = useState(state.mod)
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const set = (k, v) => setMod((m) => ({ ...m, [k]: v }))
  const missing = state.covers.filter((c) => !allBuilt(c))
  const make = async () => {
    setBusy(true); setErr('')
    try {
      const { name, author, version, description, youtube, credits } = mod
      setRes(await api('/publish', json('POST', { name, author, version, description, youtube, credits })))
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  const F = (k, label, ph, help) => (
    <div className="field">
      <label htmlFor={`m-${k}`}>{label}</label>
      <div className="field-row"><input id={`m-${k}`} value={mod[k] || ''} placeholder={ph} onChange={(e) => set(k, e.target.value)} /></div>
      {help && <p className="help">{help}</p>}
    </div>
  )
  return (
    <Dialog title="Exporter le mod" onClose={onClose} wide>
      {(close) => (<>
        <p className="muted">Crée un zip du mod à partager. Pour l'installer, il suffit de le glisser dans la fenêtre de Reloaded-II.</p>
        <div className="field-grid">
          {F('name', 'Nom du mod')}
          {F('version', 'Version', '1.0.0', 'Augmente-la à chaque nouvelle version partagée.')}
        </div>
        <div className="field-grid">
          {F('author', 'Auteur')}
          {F('youtube', 'Chaîne YouTube')}
        </div>
        {F('description', 'Description courte', '', 'Affichée dans Reloaded-II.')}
        {F('credits', 'Crédits en plus', 'Mixage : …, Mod : …')}

        {missing.length > 0 && (
          <p className="notice">{missing.length} cover{missing.length > 1 ? 's' : ''} sans audio ne {missing.length > 1 ? 'seront' : 'sera'} pas jouée{missing.length > 1 ? 's' : ''} : {missing.map((c) => c.title).join(', ')}.</p>
        )}
        {err && <p className="rl-msg">{err}</p>}
        {res && (
          <div className="rl-line publish-res">
            <span className="rl-ok"><I.Check size={13} /> {res.zip.split('\\').pop()} ({(res.size / 1048576).toFixed(1).replace('.', ',')} Mo)</span>
            <button className="btn btn-sm" onClick={() => api('/open', json('POST', { what: 'publish' }))}><I.Folder /> Ouvrir le dossier</button>
          </div>
        )}
        <div className="dialog-actions">
          <button className="btn" onClick={close}>Fermer</button>
          <button className="btn btn-primary" onClick={make} disabled={busy}>
            {busy ? <><span className="spin light" /> Création…</> : <><I.Package /> {res ? 'Recréer le zip' : 'Créer le zip'}</>}
          </button>
        </div>
      </>)}
    </Dialog>
  )
}

/* ---------- Appli ---------- */
export default function App() {
  const [state, setState] = useState(null)
  const [game, setGame] = useState(() => storage('game', 'P5R'))
  const [busy, setBusy] = useState({})
  const [dialog, setDialog] = useState(null) // {type: 'add'|'edit'|'settings'|'publish', cover}
  const [update, setUpdate] = useState(null)
  const [updating, setUpdating] = useState(false)
  const [toasts, setToasts] = useState([])
  const [dragging, setDragging] = useState(false)
  const fileRef = useRef(null)
  const pickTarget = useRef(null)
  useAudio()
  const now = audio.snapshot()

  const toast = useCallback((msg, kind = 'ok', action = null) => {
    const id = Math.random()
    setToasts((t) => [...t.slice(-3), { id, msg, kind, action }])
    setTimeout(() => setToasts((t) => t.map((x) => (x.id === id ? { ...x, leaving: true } : x))), kind === 'err' ? 6500 : 3200)
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'err' ? 6800 : 3500)
  }, [])

  const refresh = useCallback(() => api('/state').then(setState).catch((e) => toast(e.message, 'err')), [toast])
  useEffect(() => { refresh(); api('/update').then(setUpdate).catch(() => {}) }, [refresh])
  useEffect(() => store('game', game), [game])

  // Suit la construction du mod tant qu'elle tourne
  // Réglages ouverts : suit Reloaded-II (jeu ajouté, mod coché…) sans avoir à recharger la page
  useEffect(() => {
    if (dialog?.type !== 'settings') return
    const t = setInterval(refresh, 2500)
    return () => clearInterval(t)
  }, [dialog, refresh])
  useEffect(() => {
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [refresh])

  const building = state && ['pending', 'building'].includes(state.build.status)
  useEffect(() => {
    if (!building) return
    const t = setTimeout(refresh, 900)
    return () => clearTimeout(t)
  }, [building, state, refresh])

  const setCover = (c) => setState((s) => ({ ...s, covers: s.covers.map((x) => (x.key === c.key ? c : x)), build: { ...s.build, status: 'pending' } }))
  const withBusy = async (c, label, fn) => {
    setBusy((b) => ({ ...b, [c.key]: label }))
    try { const res = await fn(); if (res?.key) setCover(res); return res } catch (e) { toast(`${c.title} : ${e.message}`, 'err') } finally {
      setBusy((b) => { const n = { ...b }; delete n[c.key]; return n })
      setTimeout(refresh, 1500)
    }
  }

  const act = {
    play: (c, g) => {
      const v = c.games[g]
      const url = `/api/covers/${c.key}/play?game=${g}&v=${v.version}`
      if (now.url === url) return audio.toggle()
      audio.play(url, { title: c.title, kind: 'vf', key: `${c.key}:${g}`, text: `${state.games[g]} · remplace ${v.target_names?.join(', ') || v.targets.join(', ')}` })
    },
    movie: (c, g, m) => {
      const url = `/api/covers/${c.key}/movie?game=${g}&path=${encodeURIComponent(m.path)}&v=${m.version}`
      if (now.url === url) return audio.toggle()
      audio.play(url, { title: `${c.title} : ${m.path.split('/').pop()}`, kind: 'vf', key: `${c.key}:${g}`, text: 'Bande-son de la vidéo refaite avec la cover.' })
    },
    junction: (c, g) => {
      const url = `/api/covers/${c.key}/junction?game=${g}&v=${c.games[g].version}`
      if (now.url === url) return audio.toggle()
      audio.play(url, { title: `${c.title} : la boucle`, kind: 'vf', key: `${c.key}:${g}`, text: 'Les dernières secondes avant la fin de boucle, puis le début de boucle : c\'est ce qu\'on entend quand la musique se répète.' })
    },
    pick: (c) => { pickTarget.current = c; fileRef.current?.click() },
    upload: (c, file) => withBusy(c, 'Conversion…', async () => {
      const fd = new FormData(); fd.append('file', file)
      const res = await api(`/covers/${c.key}/source`, { method: 'POST', body: fd })
      audio.forget(`/api/covers/${c.key}/`)
      toast(`${c.title} : prête`)
      return res
    }),
    mode: async (c, g, mode) => {
      setCover({ ...c, games: { ...c.games, [g]: { ...c.games[g], mode, user_mode: mode } } })
      try { setCover(await api(`/covers/${c.key}/mode`, json('POST', { game: g, mode }))) } catch (e) { toast(e.message, 'err'); refresh() }
    },
    reveal: (c) => api(`/covers/${c.key}/reveal`, { method: 'POST' }).catch((e) => toast(e.message, 'err')),
    edit: (c) => setDialog({ type: 'edit', cover: c }),
    remove: async (c) => {
      if (!window.confirm(`Supprimer la cover « ${c.title} » ? Son fichier source est mis à la corbeille de l'outil (data/corbeille).`)) return
      try {
        await api(`/covers/${c.key}`, { method: 'DELETE' })
        setState((s) => ({ ...s, covers: s.covers.filter((x) => x.key !== c.key) }))
        toast(`${c.title} supprimée`)
        setTimeout(refresh, 1500)
      } catch (e) { toast(e.message, 'err') }
    },
  }

  const installUpdate = async () => {
    setUpdating(true)
    try {
      await api('/update', { method: 'POST' })
      for (let i = 0; i < 60; i++) {
        await new Promise((r) => setTimeout(r, 1500))
        try { await api('/state'); location.reload(); return } catch { /* redémarrage en cours */ }
      }
    } catch (e) { toast(e.message, 'err') }
    setUpdating(false)
  }

  if (!state) {
    return <div className="app"><div className="setup"><span className="spin big" /><h2>Chargement…</h2></div></div>
  }

  const covers = state.covers.filter((c) => c.games[game])
  const ready = state.covers.filter(allBuilt).length
  const r = state.reloaded
  const left = reloadedSteps(r).filter((x) => !x.ok).length
  const gamesOn = GAME_ORDER.filter((id) => gameReady(r.games?.[id]))
  const gamesMissing = GAME_ORDER.filter((id) => state.covers.some((c) => c.games[id]) && !gameReady(r.games?.[id]))
  const b = state.build
  const playingKey = now.playing || (now.url && !now.buffer) ? now.meta?.key : null

  return (
    <div className={`app ${dragging ? 'is-dragging' : ''}`}
      onDragEnter={() => setDragging(true)} onDragLeave={(e) => { if (!e.relatedTarget) setDragging(false) }} onDrop={() => setDragging(false)}>
      <header className="topbar">
        <div className="brand">
          <I.Logo />
          <h1>Covers Lab</h1>
          <span className="brand-sub">MEGATRADUCTEUR FR · PERSONA</span>
        </div>
        <div className="total" title="Covers avec un fichier audio, tous jeux confondus">
          <span className="total-bar"><span style={{ width: `${pct(ready, state.covers.length)}%` }} /></span>
          <span><b>{ready}</b> / {state.covers.length} covers prêtes</span>
        </div>
        <div className="top-actions">
          {update?.available && (
            <button className="btn btn-primary" onClick={installUpdate} disabled={updating}><I.Download /> Nouvelle version {update.latest}</button>
          )}
          <span className={`build-chip is-${b.status}`} title={b.status === 'error' ? b.message : 'Le dossier du mod se met à jour tout seul après chaque changement'}>
            {['pending', 'building'].includes(b.status) ? <><span className="spin" /> Mise à jour du mod…</>
              : b.status === 'error' ? <><I.Close size={12} /> Erreur du mod</> : <><I.Check size={12} /> Mod à jour</>}
          </span>
          <button className={`rl-chip ${left || !gamesOn.length || gamesMissing.length ? '' : 'ok'}`} onClick={() => setDialog({ type: 'settings' })}
            title="Branchement avec Reloaded-II">
            <i /> {left ? `Reloaded-II : ${left} étape${left > 1 ? 's' : ''} à faire` : gamesOn.length ? (gamesMissing.length ? `Prêt : ${gamesOn.join(', ')} (manque ${gamesMissing.join(', ')})` : `Prêt pour ${gamesOn.join(', ')}`) : 'Mod à activer dans un jeu'}
          </button>
          <button className="btn" onClick={() => api('/open', json('POST', { what: 'mod' })).catch((e) => toast(e.message, 'err'))}><I.Folder /> Dossier du mod</button>
          <button className="btn btn-primary" onClick={() => setDialog({ type: 'publish' })}><I.Package /> Exporter</button>
          <button className="btn" onClick={() => setDialog({ type: 'settings' })}><I.Gear /> Réglages</button>
        </div>
      </header>

      <aside className="sidebar">
        <nav aria-label="Jeux">
          <h2 className="side-title">Jeux</h2>
          {GAME_ORDER.map((id) => {
            const list = state.covers.filter((c) => c.games[id])
            const done = list.filter((c) => c.games[id].built).length
            const p = pct(done, list.length)
            return (
              <button key={id} className={`char ${id === game ? 'is-on' : ''} ${list.length && p === 100 ? 'is-full' : ''}`} onClick={() => setGame(id)}>
                <span className="char-name">{state.games[id]}</span>
                <span className="char-count">{list.length && p === 100 ? <I.Check size={13} /> : `${done}/${list.length}`}</span>
                <span className="char-bar"><span style={{ width: `${p}%` }} /></span>
              </button>
            )
          })}
        </nav>
        <nav aria-label="Liens">
          <h2 className="side-title">Liens</h2>
          <a className="char side-link" href={state.mod.youtube} target="_blank" rel="noreferrer"><span className="char-name"><I.Youtube /> Chaîne YouTube</span></a>
          <button className="char side-link" onClick={() => api('/open', json('POST', { what: 'sources' }))}><span className="char-name"><I.Folder /> Fichiers sources</span></button>
        </nav>
      </aside>

      <main className="content">
        <div className="head">
          <div>
            <h2 className="title">{state.games[game]} <span className="tag">{game}</span></h2>
            <p className="muted">
              {covers.length} cover{covers.length > 1 ? 's' : ''}, {covers.filter((c) => c.games[game].built).length} prête{covers.filter((c) => c.games[game].built).length > 1 ? 's' : ''}
              {gameReady(r.games?.[game]) ? ' · mod activé dans Reloaded-II' : ''}
            </p>
          </div>
          <div className="head-actions">
            <button className="btn btn-primary" onClick={() => setDialog({ type: 'add' })}><I.Plus /> Ajouter une cover</button>
          </div>
        </div>

        <div className="table" role="table">
          <div className="row cover-row row-head" role="row">
            <span /><span>Cover</span><span>Fichier source</span><span>Dans le jeu</span><span>Statut</span><span />
          </div>
          <div className="rows">
            {covers.length === 0 ? (
              <div className="empty">
                <p>Pas encore de cover pour {state.games[game]}.</p>
                <button className="btn btn-primary" onClick={() => setDialog({ type: 'add' })}><I.Plus /> Ajouter une cover</button>
              </div>
            ) : covers.map((c) => (
              <CoverRow key={c.key} c={c} game={game} games={state.games} playing={playingKey === `${c.key}:${game}`} busy={busy[c.key]} act={act} />
            ))}
          </div>
        </div>
        <p className="keys">
          Glisse un fichier audio (WAV, MP3, FLAC…) sur une ligne pour l'utiliser. <b>Remplace</b> : la cover joue à la place de la musique.
          {' '}<b>Aléatoire</b> : le jeu tire au hasard entre la cover et l'originale. Le volume est calé sur la musique d'origine et la boucle est trouvée toute seule (clique sur « boucle » pour écouter la jonction).
        </p>
      </main>

      <Player />

      <input ref={fileRef} type="file" accept="audio/*,.webm" hidden
        onChange={(e) => { const f = e.target.files[0]; if (f && pickTarget.current) act.upload(pickTarget.current, f); e.target.value = '' }} />

      {(dialog?.type === 'add' || dialog?.type === 'edit') && (
        <CoverDialog game={game} games={state.games} cover={dialog.cover} onClose={() => setDialog(null)}
          onListen={(url, title) => (now.url === url ? audio.toggle() : audio.play(url, { title, kind: 'vo', key: url }))}
          onSaved={(c, isNew) => {
            if (isNew) { setState((s) => ({ ...s, covers: [...s.covers, c] })); if (!c.games[game]) setGame(Object.keys(c.games)[0]); toast(`${c.title} ajoutée : dépose son fichier audio sur la ligne`) }
            else setCover(c)
            setTimeout(refresh, 1500)
          }} />
      )}
      {dialog?.type === 'settings' && (
        <Settings state={state} onClose={() => setDialog(null)}
          onReloaded={(res) => (res ? setState((s) => ({ ...s, reloaded: res })) : refresh())}
          update={update} onCheckUpdate={() => api('/update?force=true').then(setUpdate)}
          onInstallUpdate={() => { setDialog(null); installUpdate() }} />
      )}
      {dialog?.type === 'publish' && <Publish state={state} onClose={() => { setDialog(null); refresh() }} />}

      {updating && (
        <div className="backdrop">
          <div className="dialog updating">
            <span className="spin big" />
            <h2>Mise à jour vers la version {update?.latest}…</h2>
            <p className="muted">L'outil va redémarrer tout seul. Ne ferme pas la fenêtre noire.</p>
          </div>
        </div>
      )}

      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind} ${t.leaving ? 'is-leaving' : ''}`}>
            {t.kind === 'err' ? <I.Close /> : <I.Check />}
            <span>{t.msg}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
