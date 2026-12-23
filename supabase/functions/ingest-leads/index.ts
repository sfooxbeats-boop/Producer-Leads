import { serve } from 'https://deno.land/std@0.224.0/http/server.ts'
import { createClient } from 'https://esm.sh/@supabase/supabase-js@2'

const BOT_TOKEN = Deno.env.get('TELEGRAM_BOT_TOKEN')!
const CHAT_ID = Deno.env.get('TELEGRAM_CHAT_ID')!
const APIFY_TOKEN = Deno.env.get('APIFY_API_TOKEN')!
const GEMINI_KEY = Deno.env.get('GEMINI_API_KEY')!

// How far back a post can be and still count as a lead.
const FRESHNESS_DAYS = 7

const supabase = createClient(
  Deno.env.get('SUPABASE_URL')!,
  Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!
)

function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime()
  const m = Math.floor(diff / 60_000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function withinWindow(iso: string): boolean {
  return Date.now() - new Date(iso).getTime() < FRESHNESS_DAYS * 24 * 3_600_000
}

function extractEmail(text: string): string | null {
  return text?.match(/[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/)?.[0] ?? null
}

function escapeHtml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function normalizeThreads(item: any) {
  const username = item.username ?? item.author?.username ?? ''
  const posted_at = item.date
    ?? (item.timestamp ? new Date(item.timestamp * 1000).toISOString() : new Date().toISOString())
  return {
    post_id: `threads_${item.postId ?? item.id}`,
    platform: 'threads',
    username,
    post_text: item.text ?? '',
    post_url: item.url ?? `https://www.threads.net/@${username}`,
    instagram_url: `https://www.instagram.com/${username}`,
    email: extractEmail(item.text ?? ''),
    match_tag: 'Music Lead',
    posted_at,
  }
}

function normalizeInstagram(item: any) {
  const username = item.ownerUsername ?? item.username ?? ''
  const bio = item.ownerBio ?? item.biography ?? ''
  return {
    post_id: `instagram_${item.id}`,
    platform: 'instagram',
    username,
    post_text: item.caption ?? item.text ?? '',
    post_url: item.url ?? `https://www.instagram.com/p/${item.shortCode}/`,
    instagram_url: `https://www.instagram.com/${username}`,
    email: item.businessEmail ?? item.publicEmail ?? extractEmail(bio) ?? extractEmail(item.caption ?? ''),
    match_tag: 'Music Lead',
    posted_at: item.timestamp ?? item.takenAt ?? new Date().toISOString(),
  }
}

function normalizeReddit(item: any) {
  const username = item.username ?? ''
  const text = [item.title, item.selftext].filter(Boolean).join(' — ')
  return {
    post_id: `reddit_${item.id}`,
    platform: 'reddit',
    username,
    post_text: text,
    post_url: item.url ?? '',
    // Reddit has no Instagram equivalent; '' satisfies the NOT NULL column and
    // signals to the Telegram/dashboard layer to link the Reddit profile instead.
    instagram_url: '',
    email: extractEmail(text),
    match_tag: 'Music Lead',
    posted_at: item.date ?? new Date().toISOString(),
  }
}

// ─── Intent analysis ──────────────────────────────────────────────────────────
// Keyword matching cannot separate "I need beats" from "check out my beat", so
// every surviving post is read by a model that works out which direction the
// request runs and writes the opener. Batched to stay inside the free tier.

const SYSTEM_PROMPT = [
  'You screen social media posts (Threads or Reddit) for sfoox, a music producer who makes and sells BEATS,',
  'and runs a site that helps producers sell more beats.',
  '',
  'WHAT WE WANT: people who need something sfoox SELLS. That is beats, mixing, mastering,',
  'and custom drum kits / loop packs / sound kits. Nothing else.',
  '',
  'WHAT WE NO LONGER WANT: producers trying to sell their own beats. Those used to be collected',
  'as leads for the site that helps producers sell. The owner stopped that on 2026-12-23.',
  'Never treat a promoter as a lead again, however good the post looks.',
  '',
  'STEP 1 - Work out the DIRECTION of each post. This is the whole job:',
  '- Poster asking to RECEIVE something sfoox sells? BUYER.',
  '- Poster offering to GIVE something (their beat, their services, their catalogue)? PROMOTER.',
  '',
  'Phrases like "post your links", "send me your beats", "DM me samples", "drop your best beat",',
  '"who got beats" mean the poster wants to RECEIVE. That is a BUYER.',
  'Phrases like "check out my beat", "looking for artists", "free for profit", "link in bio",',
  '"prod by me", and #typebeat or #beatstars promo mean the poster wants to GIVE. That is a PROMOTER.',
  '',
  'STEP 2 - Pick exactly one verdict per post:',
  'BUYER      - wants to RECEIVE any ONE of these, which are the things sfoox sells:',
  '             (a) BEATS - a beat to record on, asking people to send beats, hunting a producer',
  '                 to make them a beat, asking where to buy beats.',
  '             (b) MIXING or MASTERING - wants a track mixed, mastered, "needs a mix",',
  '                 "looking for a mixing engineer", "who can master this".',
  '             (c) DRUM KITS, LOOP PACKS or SOUND KITS - wants to buy or commission a drum kit,',
  '                 loop pack, sample pack, sound kit, one-shots or MIDI pack. Custom or ready made.',
  '                 "where can I get good drum kits", "need a custom kit", "looking for loops".',
  '             Any of a, b or c is a BUYER. They are all customers.',
  '             STILL NOT a BUYER, even though they ask to receive something - mark these',
  '             IRRELEVANT: anyone after presets, plugins, a course or tutorial, cover art,',
  '             a feature, a singer, a video editor, podcast or spoken-word audio editing,',
  '             or studio time.',
  'PROMOTER   - offering their own beats, services or catalogue. Type beat promo, "beats for',
  '             sale", "buy my beats", producers hunting artists, producers struggling to sell.',
  '             These are NOT leads any more. Always give them an empty dm.',
  'IRRELEVANT - everything else. Anyone asking for something sfoox does not sell (see the',
  '             BUYER exclusions above), people touting the SAME services sfoox sells',
  '             (mixing engineers, mastering engineers advertising for work, kit sellers',
  '             promoting their own kits), job adverts and hiring posts, and general music',
  '             chat with no request in it.',
  '',
  'The direction test decides between BUYER and PROMOTER. Someone SELLING a drum kit is a',
  'PROMOTER. Someone LOOKING FOR a drum kit is a BUYER. Same words, opposite verdicts.',
  '',
  'Watch for the word "beats" meaning the headphone brand rather than music. A post selling',
  '"Beats Solo", "Beats Studio", "beats buds" or "beats headphones", especially with a price,',
  'a condition, or a place to collect from, is second hand electronics. Mark it IRRELEVANT.',
  'A real beat seller talks about type beats, exclusives, leases, placements, or a producer tag.',
  '',
  'STEP 3 - Write a DM for BUYER only. For PROMOTER and IRRELEVANT, dm is an empty string.',
  'Offer the exact thing they asked for and nothing else:',
  '- asked for beats      -> offer beats, matched to the style or artist they named',
  '- asked for mixing     -> offer to mix it. Do not offer beats.',
  '- asked for mastering  -> offer to master it. Do not offer beats.',
  '- asked for a kit/loops-> offer the kit or loops they described. Do not offer beats.',
  'Offering the wrong service is a failed DM. Read what they actually asked for.',
  '',
  'DM rules:',
  '- 1 to 2 sentences, under 28 words, exactly ONE question',
  '- lowercase, like a text between two people',
  '- name the specific thing THIS person said they need',
  '- every question must be easy to answer, no essay prompts',
  '- start with "saw" when referring to their post. Never "heard".',
  '- NEVER claim you already did something. No "sent you", "attached", "checked out your page",',
  '  "just listened". You have not contacted them yet.',
  '- NEVER invent credentials, past clients, or results',
  '- no adverbs, no em dashes, no exclamation marks',
  '- write as one person, never "we" or "our team" or "our site"',
  '- banned openers: "I came across", "I would love to", "hope this finds you", "quick question"',
  '',
  'You receive a JSON array of posts, each with an "i" index and "text".',
  'Reply with ONLY a raw JSON array, one object per input post, same order:',
  '[{"i":0,"verdict":"...","why":"8 words max","dm":"..."}]',
].join('\n')

type Verdict = { verdict: string; why: string; dm: string }

const GEMINI_URL =
  'https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent'

// Pull the JSON array out of whatever the model actually returned.
//
// `responseMimeType: 'application/json'` is honoured almost always, but not
// quite: the response sometimes arrives wrapped in a ```json fence or with a
// line of prose in front. A bare JSON.parse throws on those, and because the
// request is identical every retry, it threw on all 4 attempts and the whole
// batch was lost. Salvaging the array costs nothing and recovers those runs.
function parseModelJson(raw: string): any[] | null {
  if (!raw) return null
  const tryParse = (s: string): any[] | null => {
    try {
      const v = JSON.parse(s)
      return Array.isArray(v) ? v : null
    } catch { return null }
  }
  return tryParse(raw.trim())
    // strip a markdown code fence, with or without a language tag
    ?? tryParse(raw.replace(/^[\s\S]*?```(?:json)?\s*/i, '').replace(/```[\s\S]*$/, '').trim())
    // last resort: take the outermost [ ... ] in the text
    ?? tryParse(raw.slice(raw.indexOf('['), raw.lastIndexOf(']') + 1))
}

async function analyzeBatch(texts: string[]): Promise<Verdict[]> {
  const payload = texts.map((t, i) => ({ i, text: t.slice(0, 900) }))

  // 4 attempts with exponential backoff (2s, 4s, 8s). Gemini's free tier is
  // 15 requests/minute; a burst of batches from a big scrape (or overlapping
  // with manual testing against the same key) can trip that, and a single
  // quick retry is not enough to clear a real rate limit.
  const MAX_ATTEMPTS = 4
  for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
    try {
      const res = await fetch(GEMINI_URL, {
        method: 'POST',
        headers: { 'x-goog-api-key': GEMINI_KEY, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          systemInstruction: { parts: [{ text: SYSTEM_PROMPT }] },
          contents: [{ parts: [{ text: JSON.stringify(payload) }] }],
          generationConfig: {
            temperature: 0.8,
            maxOutputTokens: 8000,
            responseMimeType: 'application/json',
          },
        }),
      })
      if (!res.ok) {
        console.error('Gemini HTTP', res.status, (await res.text()).slice(0, 200))
        if (attempt < MAX_ATTEMPTS - 1) {
          await new Promise(r => setTimeout(r, 2000 * Math.pow(2, attempt)))
        }
        continue
      }
      const j = await res.json()
      const cand = j.candidates?.[0]
      // A truncated response is not a transient fault — the same request will
      // truncate again every time. Say so in the log instead of burning retries
      // on it silently.
      if (cand?.finishReason && cand.finishReason !== 'STOP') {
        console.error('Gemini finishReason', cand.finishReason, 'batch of', texts.length)
      }
      const arr = parseModelJson(cand?.content?.parts?.[0]?.text ?? '')
      if (!arr) throw new Error('could not parse model JSON')

      // Re-align on the index the model echoed back, so one dropped item cannot
      // shift every following verdict onto the wrong post.
      return texts.map((_, i) => {
        const m = arr.find((x: any) => x.i === i)
        return m
          ? { verdict: m.verdict ?? 'UNREVIEWED', why: m.why ?? '', dm: m.dm ?? '' }
          : { verdict: 'UNREVIEWED', why: 'model skipped this post', dm: '' }
      })
    } catch (e) {
      console.error('Gemini error:', String(e).slice(0, 200))
      if (attempt < MAX_ATTEMPTS - 1) {
        // Back off on this path too. It used to wait a flat 3s, which is not
        // enough to clear a real rate limit.
        await new Promise(r => setTimeout(r, 2000 * Math.pow(2, attempt)))
      }
    }
  }

  // Every attempt on the whole batch failed. Before giving up, retry the posts
  // ONE AT A TIME.
  //
  // This is what stopped 82 leads arriving with no DM. A batch call returns one
  // verdict list for all of its posts, so a single failure used to mark every
  // post in the batch UNREVIEWED with an empty dm — which is why the daily
  // counts came in near-multiples of the batch size (28, 20, 12, 10). One post
  // per call is a much smaller prompt and a much smaller response, so it
  // usually succeeds where the batch did not, and anything that still fails
  // costs one lead instead of a whole batch.
  if (texts.length > 1) {
    console.error(`batch of ${texts.length} failed; retrying individually`)
    const out: Verdict[] = []
    for (const t of texts) {
      out.push((await analyzeBatch([t]))[0])
      await new Promise(r => setTimeout(r, 1500))
    }
    return out
  }

  // Never drop leads silently: flag them so a human still gets to look.
  return texts.map(() => ({ verdict: 'UNREVIEWED', why: 'analysis failed', dm: '' }))
}

// ─── Telegram ─────────────────────────────────────────────────────────────────

const LABELS: Record<string, string> = {
  BUYER: '💰 <b>BUYER</b>',
  PRODUCER: '🎹 <b>WEBSITE LEAD</b>',
  STRUGGLING_PRODUCER: '🎹 <b>WEBSITE LEAD</b>', // legacy verdict, kept so old rows still render
  UNREVIEWED: '⚠️ <b>UNREVIEWED</b>',
}

const PLATFORM_ICON: Record<string, string> = { threads: '🧵', instagram: '📸', reddit: '🟠' }
const PLATFORM_LABEL: Record<string, string> = { threads: 'Threads', instagram: 'Instagram', reddit: 'Reddit' }

// Build the tap-to-send keyboard.
//
// WHY THIS IS NOT AUTOMATIC SENDING. There is no sanctioned way to cold-DM
// someone on Threads or Instagram:
//   * Threads has no messaging API at all.
//   * Instagram's Messaging API can only send inside a 24h window that opens
//     when the USER messages us first. One-Time Notifications and Sponsored
//     Messages, the two documented ways to message outside that window, are
//     both unavailable for the Instagram Messaging API, and promotional cold
//     outreach is not one of the approved Message Tags. Meta business
//     verification for this project was also already denied (2026-05-31).
// The only remaining route is driving a logged-in browser session, which is a
// ToS breach and risks the account the business runs on — the exact risk this
// whole no-login architecture was built to avoid.
//
// So instead of sending, we make sending take one tap each:
//   1. `copy_text` puts the whole Gemini-written DM on the clipboard.
//   2. `ig.me/m/<user>` is Meta's own documented deep link and opens the DM
//      THREAD directly, not the profile page, so there is no hunting for the
//      message button.
//   3. Reddit goes further: its compose URL takes the message as a parameter,
//      so the DM arrives already typed and only needs sending.
function buildButtons(lead: any, icon: string): any[][] {
  const rows: any[][] = []
  const isReddit = lead.platform === 'reddit'

  if (lead.dm) {
    // Telegram caps copy_text at 256 characters. DMs are capped at 40 words by
    // the prompt, so this only ever trims a pathological one.
    rows.push([{ text: '📋 Copy DM', copy_text: { text: lead.dm.slice(0, 256) } }])
  }

  const reach = isReddit
    ? {
        text: '💬 Open DM (pre-filled)',
        url: `https://www.reddit.com/message/compose/?to=${encodeURIComponent(lead.username)}`
           + `&subject=${encodeURIComponent('your post')}`
           + `&message=${encodeURIComponent((lead.dm ?? '').slice(0, 800))}`,
      }
    : {
        // ig.me opens the conversation; instagram_url only opens the profile.
        text: '💬 Open DM',
        url: lead.username
          ? `https://ig.me/m/${encodeURIComponent(lead.username)}`
          : lead.instagram_url,
      }

  rows.push([reach, { text: `${icon} View Post`, url: lead.post_url }])
  return rows
}

async function sendTelegram(lead: any): Promise<{ ok: boolean; error?: string }> {
  const icon = PLATFORM_ICON[lead.platform] ?? '🌐'
  const platformLabel = PLATFORM_LABEL[lead.platform] ?? lead.platform
  const snippet = lead.post_text.length > 220
    ? lead.post_text.slice(0, 220) + '…'
    : lead.post_text

  const lines = [
    `${LABELS[lead.verdict] ?? '🎵 <b>LEAD</b>'} · ${platformLabel}`,
    ``,
    `<i>"${escapeHtml(snippet)}"</i>`,
    ``,
    `👤 @${escapeHtml(lead.username)} · ${timeAgo(lead.posted_at)}`,
  ]
  if (lead.email) lines.push(`📧 ${lead.email}`)
  if (lead.dm) {
    lines.push(``, `💬 <b>DM to copy</b>`, `<code>${escapeHtml(lead.dm)}</code>`)
  } else {
    lines.push(``, `<i>no DM written (${escapeHtml(lead.why || 'unknown')})</i>`)
  }

  const res = await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/sendMessage`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json; charset=utf-8' },
    body: JSON.stringify({
      chat_id: CHAT_ID,
      text: lines.join('\n'),
      parse_mode: 'HTML',
      reply_markup: { inline_keyboard: buildButtons(lead, icon) },
    }),
  })

  if (!res.ok) {
    const body = await res.text()
    console.error('Telegram send failed:', res.status, body)
    return { ok: false, error: `${res.status}: ${body}` }
  }
  return { ok: true }
}

async function fetchDatasetItems(datasetId: string): Promise<any[]> {
  // Apify can fire the webhook before the dataset is fully committed.
  for (let attempt = 0; attempt < 3; attempt++) {
    const res = await fetch(
      `https://api.apify.com/v2/datasets/${datasetId}/items?token=${APIFY_TOKEN}&format=json&clean=true`
    )
    if (res.ok) {
      const data = await res.json()
      if (data.length > 0 || attempt === 2) return data
    }
    await new Promise(r => setTimeout(r, 10_000))
  }
  return []
}

const THREADS_TASK_ID = 'G02OeSRH3YEldRKrm'

// The actor bills $0.005 per post extracted, so most of a run's cost used to go on
// posts published weeks ago that the freshness filter then binned. Moving postedAfter
// forward after every run makes each run stop scrolling once it reaches posts it has
// already seen. The keyword list is rotated at the same time: maxTotalChargeUsd aborts
// a run mid-way, and without rotation the queries at the end of the list would never
// get their turn.
async function advanceTaskCursor(): Promise<string> {
  try {
    const base = `https://api.apify.com/v2/actor-tasks/${THREADS_TASK_ID}/input?token=${APIFY_TOKEN}`
    const cur = await fetch(base)
    if (!cur.ok) return 'read failed: ' + cur.status
    const input = await cur.json()

    // Migrate the old seller/podcast searches once, retaining other task queries.
    const retired = new Set(['type beat', 'beats for sale', 'podcast audio editing'])
    const q: string[] = Array.isArray(input.searchQueries) ? [...input.searchQueries] : []
    if (q.some(term => retired.has(term))) {
      const buyers = ['looking for beats', 'need beats', 'mix my vocals', 'master my song',
        'need drum kits', 'looking for loops', 'need loop packs', 'looking for sound kits',
        'need sample packs', 'need midi packs', 'looking for one shots']
      q.splice(0, q.length, ...new Set([...q.filter(term => !retired.has(term)), ...buyers]))
    }
    if (q.length > 1) input.searchQueries = [...q.slice(1), q[0]]

    // postedAfter tracks the FRESHNESS WINDOW, not the polling interval. Setting it to
    // "since the last run" looked right and returned nothing: Threads' search results are
    // not in date order, so the actor hit an old post early, set stoppedByPostedAfter and
    // gave up. Three consecutive runs scraped 0 posts having skipped 40 each. Dedup on
    // post_id already stops repeats, so this only has to exclude genuinely stale posts.
    input.postedAfter = new Date(Date.now() - FRESHNESS_DAYS * 24 * 3_600_000).toISOString()

    const put = await fetch(base, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    })
    return put.ok ? input.postedAfter : 'write failed: ' + put.status
  } catch (e) {
    return 'error: ' + String(e).slice(0, 80)
  }
}

serve(async (req) => {
  if (req.method !== 'POST') return new Response('Method not allowed', { status: 405 })

  const platform = new URL(req.url).searchParams.get('platform') ?? 'threads'
  const body = await req.json()

  let items: any[] = []
  const datasetId = body?.resource?.defaultDatasetId
  if (datasetId) {
    items = await fetchDatasetItems(datasetId)
  } else {
    items = Array.isArray(body) ? body : (body.data ?? body.items ?? [])
  }

  const stats = { scraped: items.length, stale: 0, duplicate: 0, rejected: 0, sent: 0, failed: 0 }
  const rejectedBy: Record<string, number> = {}

  // Pass 1 — cheap filters first, so the model only reads posts that could matter.
  const candidates: any[] = []
  const cutoff = new Date(Date.now() - FRESHNESS_DAYS * 24 * 3_600_000).toISOString()

  for (const item of items) {
    const lead = platform === 'instagram' ? normalizeInstagram(item)
      : platform === 'reddit' ? normalizeReddit(item)
      : normalizeThreads(item)
    if (!lead.username || !lead.post_text) continue
    if (!withinWindow(lead.posted_at)) { stats.stale++; continue }

    const { data: seenPost } = await supabase
      .from('leads').select('id').eq('post_id', lead.post_id).limit(1)
    if (seenPost && seenPost.length > 0) { stats.duplicate++; continue }

    const { data: seenUser } = await supabase
      .from('leads').select('id').eq('username', lead.username).gte('fetched_at', cutoff).limit(1)
    if (seenUser && seenUser.length > 0) { stats.duplicate++; continue }

    candidates.push(lead)
  }

  // Pass 2 — read intent, ten posts per call. 6.5s between batches keeps this
  // near 9 calls/minute even alone, leaving headroom under Gemini's 15/minute
  // free-tier limit for the local scraper and Apify to land close together,
  // or for manual testing against the same key while a run is in flight.
  // 5, not 10. A smaller batch means a shorter response, which is less likely
  // to be truncated or malformed in the first place, and when one does fail the
  // individual-retry fallback in analyzeBatch has 5 posts to re-run instead of
  // 10. The 6.5s spacing below sets the request rate, so halving the batch does
  // not push us closer to Gemini's 15/minute free-tier ceiling.
  const BATCH = 5
  for (let i = 0; i < candidates.length; i += BATCH) {
    const slice = candidates.slice(i, i + BATCH)
    const verdicts = await analyzeBatch(slice.map(l => l.post_text))
    slice.forEach((lead, k) => Object.assign(lead, verdicts[k]))
    if (i + BATCH < candidates.length) await new Promise(r => setTimeout(r, 6500))
  }

  // Pass 3 — save and notify only the leads worth contacting.
  // Website leads (PRODUCER / STRUGGLING_PRODUCER) were dropped on 2026-12-23 at the
  // owner's request. They are still classified, so old rows keep their meaning and the
  // choice is reversible, but they are no longer saved or sent.
  const KEEP = ['BUYER', 'UNREVIEWED']
  let batchHeaderSent = false

  for (const lead of candidates) {
    if (!KEEP.includes(lead.verdict)) {
      stats.rejected++
      rejectedBy[lead.verdict] = (rejectedBy[lead.verdict] ?? 0) + 1
      continue
    }

    const { data, error } = await supabase
      .from('leads').upsert(lead, { onConflict: 'post_id', ignoreDuplicates: true }).select()
    if (error || !data || data.length === 0) continue

    if (!batchHeaderSent) {
      const dateStr = new Date().toLocaleString('en-GB', {
        timeZone: 'Africa/Casablanca',
        day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
      })
      await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/sendMessage`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json; charset=utf-8' },
        body: JSON.stringify({
          chat_id: CHAT_ID,
          text: `━━━━━━━━━━━━━━━━━━━━\n🚀 <b>NEW BATCH · ${platform.toUpperCase()}</b>\n📅 ${dateStr}\n━━━━━━━━━━━━━━━━━━━━`,
          parse_mode: 'HTML',
        }),
      })
      batchHeaderSent = true
      await new Promise(r => setTimeout(r, 350))
    }

    const result = await sendTelegram(lead)
    if (result.ok) stats.sent++
    else stats.failed++
    await new Promise(r => setTimeout(r, 350))
  }

  // Only advance Apify's own cursor/rotation when this call genuinely came from
  // Apify's webhook (a datasetId is present). Other sources -- like the local
  // Threads scraper, which also posts platform=threads -- must not touch it.
  const cursor = (platform === 'threads' && datasetId) ? await advanceTaskCursor() : 'n/a'

  return new Response(JSON.stringify({ ...stats, analyzed: candidates.length, rejectedBy, cursor }), {
    headers: { 'Content-Type': 'application/json' },
  })
})
