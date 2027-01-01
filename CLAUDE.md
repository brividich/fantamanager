# FantaManager — regole per chi sviluppa

## Ogni pagina guida passo passo

Ogni pagina dice a chi la usa cosa fare adesso, cosa viene dopo e a che punto
è. Le procedure (creare, collegare, chiudere…) sono passi numerati: fatti con
✓, quello di adesso evidenziato col suo tasto, i successivi spiegati. Ogni
pagina ha il suo «Cosa fare in questa pagina» (`details.howto`); un messaggio
d'errore dice anche cosa fare per rimediare. Esempio: `_sala_card.html`.

## Web e app mobile devono essere uguali

La console web (`/dashboard/…`: `auctions/templates/auctions/market/*`,
`admin_*.html`, `views/admin_*.py`) e l'app mobile (`/app/…`:
`auctions/templates/auctions/app_*.html`, `views/app.py`,
`views/app_admin.py`) offrono le **stesse funzioni, con le stesse opzioni e gli
stessi testi**.

- Chi aggiunge o cambia una funzione in una delle due, la porta anche
  nell'altra **nello stesso commit**.
- Dove si può, un solo partial condiviso incluso da entrambe invece di due
  copie. I wizard di creazione sono già così:
  - «Nuovo Mercato»: `auctions/templates/auctions/_market_wizard.html`, incluso
    da `app_mercato.html`, `app_regia.html`, `market/hub.html`, `market/buste.html`;
  - «Nuova Competizione»: `auctions/templates/auctions/_competition_wizard.html`,
    incluso da `app_lega.html` e `admin_competitions.html`.
  Un nuovo tipo, formato o regola si aggiunge nel partial, non nella pagina.
- Anche le schermate di gestione sono partial condivisi:
  - una sessione di mercato: `market/_session_manage.html`, in
    `market/session.html` (console) e `app_regia_session.html` (app);
  - gli scambi (ratifiche, regole, periodi): `market/_trades_manage.html`, in
    `market/scambi.html` (console) e `app_regia_trades.html` (app).
  «Importa rose squadre» è `_rose_import.html`, lo stesso in Calciatori →
  Listone e nella pagina Importa.
  La lista «Chi lasceresti andare» delle buste è `market/_release_list_form.html`,
  la stessa per il manager (`app_mercato.html`) e per l'admin che la compila
  per una squadra (`_session_manage.html`).
  I dati arrivano da `session_manage_context` / `trades_manage_context`
  (`views/admin_market.py`). Ogni form manda `next` = la pagina da cui parte,
  così l'azione torna lì (console o app); `_back()` accetta solo indirizzi del sito.
- Giornate, voti e calcolo: `_giornate_manage.html`, in `admin_giornate.html`
  (console) e `app_giornate.html` (app); una sola view, `admin_giornate`
  (`views/admin_voti.py`), che sceglie la cornice dall'indirizzo. In alto la
  giornata con i suoi tre passi (formazioni → voti → punteggi), sotto le schede
  Risultati, Formazioni, Voti (live, file, a mano) e Regole: una cosa nuova va
  nella scheda giusta, non in fondo alla pagina.
- Il campo della formazione: `_formation_pitch.html`, in `app_formazione.html`
  (il manager, prossima giornata) e nell'editor dell'admin per una giornata
  qualsiasi (`admin_formazione.html` console, `app_regia_formazione.html` app,
  testata `_formation_admin_head.html`; view `admin_formation_edit`).
  Un tocco sulla figurina e uno su chi entra: le figurine le disegna lo script,
  ma si salvano i `<select name="starter">` che stanno sotto.
- La settimana della lega (giornata, tasto del passo di adesso, partite, rose
  posto per posto, da sistemare): `_week.html`, prima scheda della Dashboard
  della console e della Regia dell'app; dati da `league_week`
  (`services/week.py`), test in `test_week.py`.
- La classifica del campionato: `_league_table.html`, in Home e Lega (app) e in
  Competizioni (console). Prossima sfida, classifica e premi di giornata
  vengono da `services/matchday_view.py`; il tabellino è `_match_sides.html`,
  i voti di una squadra `_live_team.html`. Maglie e foto: `{% maglia club %}` e
  `{% figura player %}` (`{% load fm_calcio %}`), mai l'indirizzo esterno.
- Calciatori: `_footballers.html`, in `admin_footballers.html` (console) e
  `app_footballers.html` (app); dati da `footballers_context`
  (`views/footballers.py`). Due schede: **Listone della lega** (la prima,
  `_listone.html`: i `Player` della lega con stato e quotazione; a chi gestisce
  la lega gli strumenti — importa listone, rose, schede, statistiche; Assegna,
  Svincola, ✕) e **Anagrafica Serie A** (API-Football, unica per tutte le
  leghe). Il listone non dipende da API-Football. La vecchia pagina
  «Giocatori» (`/dashboard/players/`, `/app/regia/giocatori/`) è un rinvio qui:
  i link al listone usano `{% purl 'admin_footballers' %}`.
- Le rose della lega (squadra per squadra, reparti, Assegna, Svincola,
  Crediti): `_rose_manage.html`, nella scheda Rose della Dashboard della
  console (`dashboard/_home_sport.html`) e nella scheda Rose della Regia
  dell'app (`app_regia.html`); dati da `rose_manage_context` (`views/rose.py`).
- Le regole della lega (nome, crediti, sistema di gioco, rosa, scambi,
  contratti, tetto): `_league_settings_fields.html` (+ stile e script in
  `_league_settings_assets.html`), nella pagina **Impostazioni lega**
  (`admin_league_settings.html`, `dashboard/lega/impostazioni/` e
  `app/regia/lega/impostazioni/`, che riassume anche le regole con una
  pagina loro: mercati, periodi degli scambi, punteggi, competizioni, squadre)
  e nell'editor di ogni lega in Configurazione (`admin_config.html`). Una
  nuova regola della lega va in quel partial e, se ha una pagina sua, nel
  riassunto di Impostazioni lega.
- Lo storico della lega (albo d'oro e classifica di sempre), che vedono anche i
  manager: `_season_history.html`, in `admin_storico.html` (console) e
  `app_storico.html` (app, dalla pagina Lega); dati da `league_history`
  (`services/history.py`). I titoli di prima del programma li scrive l'admin in
  fondo alla stessa pagina (`PastWinner`, `save_past_winner`): una competizione
  che si gioca qui resta del programma.
- Il tabellone del budget (per squadra: budget a disposizione, tetto
  iniziale e spendibile, totale spesa, voci e movimenti della stagione), che
  vedono tutti i membri della lega: `_tabellone.html`, in `admin_tabellone.html`
  (console, scheda di «Stagione e storico») e `app_tabellone.html` (app, dalla
  pagina Lega); dati da `tabellone` (`services/economy.py`). Non tiene conti
  suoi: legge `RosterLog` e gli scambi conclusi, e il budget di inizio stagione
  è «a disposizione meno i movimenti». **Un nuovo movimento di soli crediti
  scrive una riga `RosterLog` con `money`** (Decreto, premio, extra cap, a
  mano), altrimenti finisce nel budget di inizio stagione.
- Le squadre della lega (email e inviti, account del portale, link e QR,
  scheda): `_teams_manage.html`, in `admin_participants.html` (console) e
  `app_regia_teams.html` (app); dati da `teams_manage_context`
  (`views/admin_participants.py`). Colonne e schede seguono la larghezza del
  riquadro (container query), non della finestra: la colonna dell'app è più
  stretta della pagina della console.
- I contratti della squadra (dichiara i rinnovi, dado rinnovo, dadi degli
  acquisti, scommessa Under 21): `_my_contracts.html`, in `app_contratti.html`
  (app, Squadra → Contratti, sempre raggiungibile) e nella scheda dei rinnovi di
  `app_mercato.html`; dati da `_contracts_ctx` (`views/app.py`). L'admin fa le
  stesse cose per ogni squadra in `admin_contracts.html`. I dadi passano tutti
  da `_dice_roll.html` (un form con `data-dice`); **il filmato della firma**
  (`_contract_clip.html`) è solo di chi allena: la console non lo include e in
  «Vedi come» non c'è (`contract_clip`). L'esito lo decide sempre il server
  prima dell'animazione. Test: `ContractsPageTests` in `test_contracts.py`.
- Le altre pagine della console girano anche nell'app con la **stessa view e lo
  stesso template**: cambia solo la cornice. Il template estende
  `page_frame|default:"auctions/_frame_console.html"` e riempie il blocco
  `page`; la view aggiunge `**page_frame(request, league)` al contesto
  (`views/common.py`), che dall'indirizzo `/app/regia/…` sceglie
  `_frame_app.html` (guscio dell'app) invece di `_frame_console.html` (testata
  della console). Sono così Contratti, Stagione, Importa, Export,
  Impostazioni, Competizioni, Mercato (hub, buste, asta, movimenti) e Nuova
  asta; la Dashboard della console nell'app è la Regia.
  - Una pagina nuova: stessa view su due indirizzi (`dashboard/…` e
    `app/regia/…`), la coppia in `APP_PAGES` e in `FRAMED_PAGES`
    (`auctions/tests/test_app_pages.py`).
  - I link fra pagine usano `{% purl 'nome' %}` (`{% load fm_pages %}`): nella
    console è `{% url %}`, nell'app porta alla pagina dell'app se c'è.
  - Ogni form manda `next`; la view ci torna con `safe_next` o, se aggiunge
    la sua query, con `back_to_page`.
  - Se la pagina mostra già i messaggi: `page_frame(..., own_messages=True)`,
    così l'app non li ripete.
- I report di mercato da stampare (verbale di spoglio `print_market_buste.html`;
  registro dell'asta, scambi e stagione su `_print_base.html`, dati da
  `services/reports.py`, view in `views/reports.py`) hanno un indirizzo nella
  console (`dashboard/market/report/…`) e uno nell'app (`app/mercato/report/…`)
  con lo stesso template e lo stesso CSV.
- I test di parità confrontano web e app: `MarketWizardParityTests` e
  `MarketManageParityTests` in `auctions/tests/test_market.py`,
  `CompetitionWizardParityTests` in `auctions/tests/test_competitions.py`,
  `FootballersPageTests` in `auctions/tests/test_footballers.py`,
  `TeamsPageTests` in `auctions/tests/test_participant_accounts.py`,
  `AppPagesParityTests` in `auctions/tests/test_app_pages.py`,
  `GiornatePageTests` e `AdminFormationEditorTests` in `auctions/tests/test_voti.py`,
  `HistoryPageTests` in `auctions/tests/test_competitions.py`,
  `TabelloneTests` in `auctions/tests/test_tabellone.py`,
  `RegolamentoPageTests` in `auctions/tests/test_regolamento.py`,
  `RosePanelParityTests` e `LeagueSettingsPageTests` in
  `auctions/tests/test_rose_settings.py`.

`PlayedLeaguePagesTests` (`test_giornata_rules.py`) apre ogni pagina senza
parametri, app e console, su una lega con sei giornate calcolate: una pagina
nuova ci entra da sola.

## Asta live: una sola connessione

Offerte (`bid.html`), maxischermo (`screen.html`) e regia
(`dashboard/_live_js.html`) si collegano all'asta solo con `fmLiveSocket`
(`base.html`): riconnessione con attese crescenti e al risveglio del telefono,
`sync` numerato ogni 4 s (recupera gli eventi persi e misura il ritardo),
connessione senza risposta per 10 s chiusa e riaperta. Il timer parte da
`performance.now() - live.lagMs()`: lo stato è partito dal server un attimo
prima. Mai un `new WebSocket` in una pagina.

## Dati del server nell'HTML: solo con `fmEsc`

Nomi di squadre, giocatori, club e ogni altro dato che arriva da import o da
input degli utenti, se finisce in `innerHTML`, `insertAdjacentHTML` o in una
template string HTML, passa da `fmEsc()` (`base.html`, l'unica funzione di
escape: niente copie locali); altrimenti si scrive con `textContent`. Un ruolo
diventa una classe CSS solo con `fmRole()` (P D C A, altrimenti nessuna).
`InnerHtmlStaticTests` (`test_xss_templates.py`) controlla tutti i template.
La Content-Security-Policy (`middleware.ContentSecurityPolicy`) è la seconda
difesa, non la prima.

## Asta live: il database che si ferma

Sul PC tutte le chiamate al database passano da una coda sola e SQLite ha un
solo scrittore: un import pesante o l'antivirus che blocca il file fermano
offerte e ticker insieme.

- Un'offerta conta da quando arriva al server (`received_at`, timbrato in
  `AuctionConsumer.receive`), non da quando il database la scrive; il ticker
  chiude il lotto solo se era scaduto quando ha chiesto (`as_of`).
- Dopo un fermo di almeno 1,5 s la prima chiamata restituisce al timer del
  lotto e delle buste i secondi persi, una volta sola (`services/stall.py`);
  la regia lo vede nell'avviso del ticker. **Una nuova chiamata del live che
  guarda il tempo riceve quando è partita e passa da `stall.give_back`.**
- Lo scheduler (`run_scheduler`, un altro processo) non chiude i lotti di
  un'asta il cui ticker è vivo: il ticker scrive `Auction.ticker_seen_at` al
  massimo ogni 2 s, lo scheduler salta le aste col battito più giovane di
  10 s e altrimenti chiude con `as_of` e 3 s di margine (`CLOSE_GRACE`,
  `services/scheduler.py`).
- Un errore del database non chiude la connessione: l'offerta torna indietro
  con `server_busy` («rilancia di nuovo»).
- Tante offerte insieme (`consumers.py`): offerte, buste e sync girano a parte
  (`_spawn`), così il telefono continua a ricevere la sala mentre la sua
  offerta aspetta; per telefono una in corso e una in attesa (`BID_QUEUE`), il
  tocco in più torna subito con `bid_pending`. Lo stato dopo i rilanci parte
  una volta per raffica (`_request_state`, 50 ms). `dispatch` salta
  `aclose_old_connections` di channels, che passava dal thread del database
  per ogni messaggio: **nel consumer il database si tocca solo con
  `database_sync_to_async`**. Prova: 30 squadre che premono insieme ogni
  300 ms, risposta in 0,4 s (al peggio 1,3 s), conti giusti.
- SQLite: WAL, `BEGIN IMMEDIATE`, attesa fino a 30 s, `synchronous=FULL` (un
  calo di corrente non perde un giocatore aggiudicato). All'avvio dell'app del
  PC `backup.repair_at_startup` mette da parte un database rovinato e rimette
  l'ultima copia integra.

## Asta in sala: la lega va dal sito al PC e torna

FantaManager gira sul sito (NAS, VPS: la lega tutto l'anno) e sul PC in sala
(app desktop: l'asta, anche senza internet). `services/sala.py` li collega;
chi usa il PC da solo non ci passa mai.

- Sul sito l'admin genera la chiave della lega (Impostazioni → scheda →
  «Asta in sala»; si mostra una volta, il sito tiene l'impronta in
  `League.sala`). Il PC scarica la lega con indirizzo e chiave
  (`/api/sala/v1/scarica/`): il sito la **blocca**, il PC ne fa una copia
  collegata (`sala["link"]`, con gli id del sito) e ci gioca l'asta.
- Alla fine il PC rimanda lo stato finale di rose, crediti e contratti più il
  registro movimenti (`/risultati/`): il sito lo applica tutto o niente e si
  sblocca. «Annulla e sblocca» (`/sblocca/`) lascia il sito com'era.
- Mentre è bloccata, ogni cambio di rose, crediti o listone della lega
  solleva `LeagueLocked` (`sala.ensure_unlocked`, chiamato in ogni servizio
  che li scrive e nelle view che scrivono direttamente); `SalaLockGuard`
  (`middleware.py`) lo trasforma in messaggio o JSON 423. **Un nuovo
  servizio che scrive rose, crediti o listone chiama `ensure_unlocked`.**
  Formazioni, voti, nomi e il resto restano liberi.
- Chi gioca da fuori sala entra dal **tunnel** del PC (`remote.py`), ma
  dall'app del sito: quando il tunnel apre, cambia o chiude, `remote` avvisa
  chi ascolta (`on_public_url`) e `sala.publish_live` manda al sito
  l'indirizzo e il codice di ogni squadra sul PC (`/live/`). Nella home
  dell'app del sito compare «Asta in corso in sala» → `app_sala_enter`, che
  porta nell'asta già riconosciuti. Se il tunnel cade si riapre da solo
  (finché la regia non preme «Disattiva») e il nuovo indirizzo riparte.
- Con l'asta raggiungibile da internet (`PUBLIC_TOKENS_REQUIRED`) la
  connessione in tempo reale accetta solo le squadre dell'asta, chi gestisce
  la lega e il maxischermo aperto col suo codice (`screen_ok_<id>` in sessione).

## API-Football ferma

API-Football (`providers/apifootball.py`) può non rispondere (rete, chiave,
piano, limite del giorno): la lega non si ferma mai per questo.

- Ogni chiamata passa da `_get`. Dopo un errore che vale per tutti l'API è
  «ferma» (`outage()`, in cache: 5 min la rete, 30 la chiave, fino a
  mezzanotte UTC il limite del giorno) e le chiamate vere falliscono subito.
  **Un tasto premuto dall'admin chiama `retry_now()` prima di chiamare l'API**;
  le cose automatiche (dopo l'import del listone, scheduler, sync in
  background) aspettano.
- Una pagina che usa l'API mostra `_api_status.html` (con `api_status` =
  `apifootball.status()` e un `remedy`: cosa fare intanto). Nelle pagine
  niente attese del limite al minuto (`paced(..., sleep=impatient)`).
- Il listone della lega (Calciatori → Listone) non dipende dall'API.
- Anagrafica: un calciatore esce dalla Serie A solo se manca in due
  aggiornamenti completi di fila (`missed_syncs`, `MISSES_TO_LEAVE`); una rosa
  vuota o più di un terzo di assenti = risposta sbagliata, non conta. Uno
  svincolato uscito con voti, buste o liste non si cancella.
- Voti live (`services/voti_live.py`): ogni lega chiede la *sua* giornata di
  Serie A (`serie_a_matchday`), una chiamata per giornata di Serie A; il sync
  in background prende la giornata che ogni lega sta giocando, non crea
  giornate, non tocca i punteggi scritti a mano e dopo errori aspetta di più.

## Formazioni: una per giornata

Si schiera per la prossima giornata ancora da giocare (`target_giornata`,
`services/formation.py`); il salvataggio scrive l'ultima formazione
(`Formation`, il modello per le giornate dopo) e la copia della giornata
(`MatchdayFormation`). Quando la giornata parte (blocco a mano, primo sync live,
import dei voti o scadenza `Giornata.starts_at` applicata dallo scheduler
`run_scheduler` o alla prima visita: `lock_formations`) ogni squadra ha la sua copia e da lì non
cambia più: i ricalcoli usano quella, anche se la rosa poi cambia. L'ordine
della panchina lo sceglie il manager ed è la priorità dei cambi. Capitano e vice
(`captain_id`/`vice_id`) stanno fra i titolari e seguono la copia della giornata;
valgono solo se la lega accende `captain_enabled` nelle Regole di punteggio.
Un titolare che lascia la rosa dopo il salvataggio lascia il posto **vuoto**
(`vacant`, gli indici dei posti): la panchina lo copre come un senza voto
(conta fra i cambi) e il manager lo legge in Home e in Formazione; un posto
lasciato vuoto dal manager resta vuoto. Nel Mantra entra solo chi può stare
nel posto del modulo (`scoring.can_replace`). Le due regole valgono per le
copie scritte al blocco (`MatchdayFormation.vacant`, `slot_subs`): quelle di
prima si ricalcolano con i cambi di allora. **Una nuova regola dei cambi non
deve cambiare le giornate già calcolate.**
La formazione degli altri si vede solo a giornata partita: chi la mostra
passa da `lineup_visible` (`services/formation.py`); la lega può tenerle
pubbliche (`League.lineups_public`, in Impostazioni lega).
L'admin della lega modifica la formazione di ogni squadra per qualsiasi
giornata dalla pagina Giornate (`admin_save_matchday_formation`): tocca solo
la copia di quella giornata e, se la giornata ha già punteggi dai voti, li
ricalcola.

**Carica formazioni** (`admin_lineup_import.html`, `services/lineup_import.py`,
console e app): da un testo incollato o un file, per tutte le squadre. La
squadra la dice il giocatore (sta in una rosa sola), l'ordine è quello del testo.
Un nome che vale per due giocatori o non è in nessuna rosa non si indovina: la
squadra resta da correggere. Chi quel giorno era in rosa e oggi no si cerca nel
resto del listone (stesso nome, ruolo e club) e vale solo per quella giornata:
`MatchdayFormation.former_ids`, che il blocco e i ricalcoli rispettano
(`_owned(team, giornata)`); la rosa di oggi non cambia. Se ha cambiato club (e i
movimenti non dicono che è passato di lì) o non è più nel listone, la riga arriva
**senza spunta**: con la spunta dell'admin chi manca si crea fuori listone. Chi ha
voti, buste o una formazione non si cancella dal listone (`history_ids`). Un import
delle rose scrive le differenze nel registro (`services/roster_moves.py`, crediti a
zero): **chi cambia `owner` lascia sempre una riga `RosterLog`**. Nessun download da Fantapazz: il testo lo copia
l'admin. Una partita vera copiata dal sito è in
`tests/data/formazioni_fantapazz.txt` (letta da `_blocks`): un formato nuovo si
aggiunge con il suo esempio.

**Carica calendario** (`admin_calendar_import.html`, `services/calendar_import.py`,
console e app, da Competizioni): stesso modo, per un campionato a scontri diretti.
Una giornata entra solo se è completa (ogni squadra una volta); le partite
prendono il posto di quelle create dal programma. Totali e gol del testo entrano
come punteggi a mano solo dove non ce ne sono. Il calendario vero di Fantapazz è in
`tests/data/calendario_fantapazz.txt`.

## Tetto salariale, Decreto e premi

Tetto (`League.salary_cap_enabled`, fasi e voci in `services/salary.py`) e
Decreto Salvacalcio sono separati: l'admin accende il **Decreto invernale**
(metà stagione, `decree_mid_enabled`) e/o l'**estivo** (fine stagione,
`decree_final_enabled`) in Stagione o in Impostazioni lega. Partono con «Metà
stagione» / «Nuova stagione» o con «Assegna ora» (`season.award_decree_now`),
una volta per stagione (`DecreeAward`). I premi delle competizioni stanno in
`Competition.settings["prizes"]` (passano alla stagione dopo con la
competizione) e si assegnano una volta (`PrizeAward`, `services/prizes.py`).
Decreto e premi accreditano con `salary.add_credits` (oltre il budget massimo
si brucia).

## Regole di punteggio della lega

Soglie dei gol, bonus e malus stanno in `Season.rules` della stagione corrente
della lega, sopra `scoring.DEFAULTS` (Fantacalcio classico). Si leggono sempre
con `scoring.effective_rules(...)`: mette i default e azzera le voci spente
(`rules["off"]`). Si cambiano dalla pagina Giornate (`_scoring_rules.html`,
view `admin_scoring_rules`); `recompute_season` le applica alle giornate già
giocate. Un nuovo bonus si aggiunge a `DEFAULTS`, al motore e a `RULE_GROUPS`
(`views/admin_voti.py`).

## Regolamento della lega

Il testo di riferimento è il Regolamento Lugnanese (agosto 2026). Le sue voci
stanno in `services/regolamento.py` (`ITEMS`) e la pagina **Regolamento**
(`admin_regolamento.html`, scheda accanto a Impostazioni lega, console e app)
le confronta con quelle della lega: in vista solo le diverse, il resto in
sezioni da aprire. «Applica» scrive il valore nella regola della lega; poi
comanda la lega, che lo cambia a mano nella sua pagina. **Una nuova regola con
un valore va in `ITEMS`; una che il programma non fa va in `BY_HAND`.** Le
giornate giocate si ricalcolano solo con la spunta.

- Gol vittoria e gol pareggio (`goal_win`, `goal_draw`): nessun file li porta,
  l'admin li segna in Giornate → Voti (`admin_giornata_decisive`); un nuovo
  import dei voti non li tocca.
- Panchina (`bench_limits`, solo Classic): si taglia al blocco
  (`scoring.limit_bench`); chi ha giocato con la panchina intera la tiene.
- Classifica a pari punti: sempre `scoring.table_key` (`table_order`).
- Penalità in classifica: `Competition.settings["penalties"]`, scritte a mano
  in Competizioni; non passano alla stagione dopo.
- Coppa dalla classifica: `seed_after` e `seed_teams` (il tabellone esce da
  solo, `seed_cup`), `final_single` per la finale secca.
- Coppe europee (`services/europa.py`): tre competizioni legate da
  `settings["europe"]` (`girone`, `champions`, `europa`); il girone ha le sue
  squadre in `settings["teams"]` e non è mai il campionato
  (`main_competition`) né un titolo nello storico.
- La classifica per tetto e Decreto è quella del campionato
  (`salary.app_ranking`), mai le partite di coppa.

## Voto base: rating o voto algoritmico

Ogni lega sceglie da dove viene il voto in pagella (`Season.rules["vote_source"]`:
`rating`, `algoritmico`, `algoritmico_provvisorio`), dalla sezione «Voto base»
di `_scoring_rules.html`. Fonte e regole dell'algoritmo si leggono solo con
`voto_algo.vote_source_for(season)` / `voto_algo.algo_rules_for(season)`
(`services/voto_algo.py`: default → piattaforma del Supervisor → ritocchi della
lega in `Season.rules["algo"]`), mai `ALGO_DEFAULTS` direttamente. Il sync live
fa una sola chiamata API per giornata e sceglie il voto lega per lega; il voto
algoritmico salva in `PlayerPerformance.vote_detail` anche la riga della
partita, così `recompute_season` lo rifà senza API. Calibrazione:
`manage.py calibra_voto_algoritmico --league <id> [--apply]`.

I voti di riferimento di fonti esterne (`AlgoReference`, caricati a mano dal
superuser nella pagina Supervisor → Voto algoritmico) sono solo materiale di
taratura: non entrano mai in `PlayerPerformance`, pagine di lega, app, export o
endpoint non da superuser, e nessun modello di lega li referenzia
(`IsolationTests` in `test_voto_riferimenti.py`). Nessun download automatico
né scraping. La taratura (`auctions/voto_taratura.py`) propone, non salva.

## Voti dal file, anche a metà giornata

`admin_upload_voti` accetta il file più volte: `import_voti_giornata(final=None)`
chiude la giornata solo quando ogni club del listone (con almeno 11 giocatori) ha
voti (`clubs_to_play`), altrimenti la lascia `LIVE` con `live_source =
voti_live.FILE_SOURCE`, che il sync automatico non tocca. A giornata `LIVE` chi è
in un club senza voti deve giocare (`pending_ids` → `score_lineup(pending=…)`):
non si sostituisce, e la riserva che deve giocare tiene il suo turno. **Una
giornata `LIVE` non conta in classifiche, coppe, premi e storico** (nelle coppe:
`knockout.is_final`). La redazione scelta sta in `Season.rules["file_source"]`
(`VOTE_FILE_SOURCES`, `services/voti.py`). Voti e totali si scrivono con
`|punti` (`fm_calcio`), mai `floatformat:1`: esistono i quarti di punto.
Lo «Scarica voti» di Fantapazz ha i titoli su due righe (`_split_newsrooms`:
redazione sopra, sue colonne sotto) e i rigori segnati **fuori** dai gol segnati.
Dai siti dei voti nessun download automatico: i loro termini lo vietano.

## Punteggi a mano

Una lega che gioca su un altro sito (Fantapazz esporta solo un'immagine della
partita) scrive per ogni giornata il totale di ogni squadra nella pagina
Giornate (`admin_giornata_manual_scores` → `set_manual_scores`,
`services/scoring.py`): i gol vengono dalle soglie della lega se non scritti,
poi risultati e classifiche come da voti. Le righe hanno `breakdown.manual`;
il Live mostra quei totali. Un import dei voti o un sync live li ricalcola dai
voti; la correzione di una formazione no.

## Barre di pulsanti: sempre su una riga

Nessuna barra di pulsanti, link o chip (azioni di pagina, sotto-navigazione,
filtri a chip) va a capo su due righe, a nessuna larghezza.

- Alla riga si mette la classe `fm-onerow` (`static/css/console.css`): resta
  su una riga e, se non ci sta, scorre di lato con una sfumatura sul lato dove
  c'è altro. Il titolo della pagina sta fuori dalla riga.
- Se la riga è dentro un contenitore flex in colonna, quel contenitore vuole
  `min-width: 0`, altrimenti si allarga quanto la riga ed esce dallo schermo.
- Il menu della console (`_console_head.html`) è una colonna fissa a sinistra
  da 1100px in su; sotto, si apre dal tasto ☰ in alto. I numeretti gialli
  vengono da `menu_counts` (`services/week.py`).
- Ogni voce del menu ha il nome della pagina a cui porta (e lo stesso
  nome, ordine e gruppi — Questa settimana, La lega, Il presidente — negli Strumenti della Regia dell'app). Due pagine vicine sono
  una voce sola, con le schede in cima a entrambe (`_page_tabs.html`):
  «Stagione e storico» (Stagione | Storico), «Importa ed esporta» (Importa
  rose | Riepilogo ed export). «Leghe e salvataggi» (`admin_config`) tiene
  anche i salvataggi da riprendere.

## Tema chiaro e scuro

Ognuno sceglie **Scuro** (predefinito), **Chiaro** o **Automatico** (come il
dispositivo) in «Tema»: `_theme_switch.html`, in «Il mio account» (console e
app) e in Altro (app); scorciatoia ☀/☾ nella barra della console e nel menu
dell'app. La scelta sta in `localStorage` (`fm-theme`), vale per console e app
su quel dispositivo e la applica `fmTheme` (`base.html`) prima del primo
disegno, insieme al colore della barra del telefono.

- I colori stanno nei token di `static/css/console.css`: `:root` ha i valori
  scuri, `html.light-theme` gli stessi token chiari. **Un token nuovo vuole
  tutti e due i valori** (`ThemeTokensTests`, `test_theme.py`).
- Nelle pagine niente bianco fisso su un fondo della pagina: titoli e cifre
  forti `var(--fm-strong)`; veli e hover `rgba(var(--fm-tint-rgb), a)`; campi
  `--fm-input-bg`; pozzetti `--fm-well` o `rgba(var(--fm-deep-rgb), a)`;
  pannelli `rgba(var(--fm-navy-rgb), a)`; dialoghi `--fm-scrim`, `--fm-pop`.
  Rossi, verdi, gialli e azzurri chiari: i token `--fm-red-400`,
  `--fm-green-500`, `--fm-amber-500`… (sul chiaro diventano più scuri).
  Il bianco resta bianco solo sopra un pieno colorato (tasto primario, badge
  rosso); sul colore dell'accento il testo è `--fm-on-accent`.
- **La veste di app e console è un album di figurine**: un calciatore è una
  figurina (`.fg` dentro `.fg-grid`: ruolo, numero grande, maglia, nome, riga in
  fondo), un posto libero in rosa è `.fg-hole`. Tutto in `static/css/calcio.css`
  (sostituisce, non aggiunge); i colori solo nei token di `console.css`.
- La testata dell'app ha i colori della squadra (`--kit-a`, `--kit-b` e
  l'inchiostro leggibile, da `services/team_colors.py`: `{% divisa team %}`),
  scelti da chi la allena in Profilo o dall'admin in Squadre → Scheda
  (`_team_colors.html`, view `team_colors_save`). La console è verde
  (`--fm-rail`). Il giallo (`--fm-note`) sta solo su quello che chiede
  qualcosa a chi legge.
- Riquadri pieni senza bordo, niente riquadri dentro riquadri, ombre,
  sfumature, pillole, maiuscole spaziate o emoji; testo mai sotto i 13px. Il
  carattere è Barlow (`static/fonts/`, serviti dal sito). Veli dell'accento:
  `rgba(var(--fm-accent-rgb), a)`. Una barra di schede nuova entra nell'elenco
  di «Schede» in `calcio.css`.
- Una pagina di gestione usa i pezzi `pn-*` di `calcio.css` (passi `pn-steps`,
  passi numerati `pn-num`, riga di campi `pn-line`, tasti `pn-acts`, parti
  secondarie in `details.pn-more`) e le righe `fc-rows`: niente stili suoi nella
  pagina.
- Il Supervisor ha la sua colonna (`_supervisor_head.html`, voce accesa da
  `sup_tab`); il menu ☰ di console e Supervisor è `_menu_js.html`.
- La regia dell'asta (`admin_dashboard.html`) è a due colonne: lotto
  (`dashboard/_live_board.html`), comandi (`_live_controls.html`) e prossimi
  (`_live_next.html`) a sinistra, `_live_side.html` a destra. La maglia del
  lotto arriva nello stato (`player.kit`) e si disegna con `fmKit` (`base.html`).
- Restano fuori dal tema le stampe (fondo bianco loro), le email, il
  maxischermo (`data-theme-fixed="dark"`, token suoi in `body.role-tv`) e l'erba del campo della formazione.

## Ogni lega è separata

Mercati, sessioni, scambi e regole valgono solo per la lega in cui sono creati.
L'unica cosa comune è l'anagrafica dei calciatori (`Footballer`, da
API-Football, ruoli corretti solo dal superuser): è il listone di default delle
leghe senza una lista propria (`League.own_listone`), ma i giocatori di ogni
lega (`Player`, con rosa, costo e contratto) restano della lega.
Gli svincolati si leggono solo con `Player.objects.free_agents()` (o
`player.is_free_agent`): senza squadra **e** nel listone (`Player.in_listone`,
falso per chi è uscito dal listone o dalla Serie A; resta per lo storico).
L'admin di una lega (proprietario o co-admin in `league.admins`) gestisce solo
le sue leghe: usare `user_can_manage_league` / `manageable_leagues`
(`views/common.py`), mai il solo `league.owner`.
Una squadra ha fino a due account (`Participant.user` e il secondo
allenatore `co_user`): le squadre di un account si cercano con
`Participant.objects.of_user(user)` e «è la sua squadra» con
`participant.has_account(user)`, mai col solo `user`. Il secondo lo apre
l'admin dalla pagina Squadre (`slot=2` in `admin_participant_account`,
`_team_account_slot.html`), col link del secondo allenatore
(`co_invite_token`, una volta) o con l'invito per nome a un account senza
squadra nella lega (`co_invite_user`: accetta solo lui, da
`_co_invites_pending.html` → `co_invite_answer`); invito e codice della
squadra collegano solo il primo.
Una squadra creata per sbaglio si elimina dalla sua Scheda nella pagina
Squadre (`services/teams.py`): i giocatori tornano svincolati. Se ha già una
storia (punteggi, partite calcolate, offerte, buste, scambi) non si elimina.
Una squadra **doppia** (lo stesso nome scritto in un altro modo: `team_key`,
`likely_duplicates`) si **unisce** a quella che resta dalla stessa Scheda
(`merge_teams`): giocatori, account, movimenti, offerte e formazioni passano
lì; la pagina Squadre avvisa delle coppie sospette. L'import delle rose cerca
la squadra anche per `team_key`, così non ne crea una doppia.

## Ricerca nella lega

La ricerca rapida della console («Cerca o salta a…», Ctrl+K,
`dashboard/_home_cmd_palette.html`) e il Cerca dell'app (Altro,
`_league_search.html`) chiedono a `league_search` (`views/search.py`, due
indirizzi: `dashboard/cerca/` e `app/cerca/`) calciatori, squadre,
competizioni, mercati e aste della lega; lo script è uno solo
(`_league_search_js.html`, risultati con `textContent`). Un campo Cerca nuovo
cerca nei dati (nel database o con quella view), non solo fra le etichette.

## Stagioni

`start_new_season` chiude la `Season` corrente e ne apre una nuova
(`roll_season`, `services/competitions.py`) con le stesse regole e competizioni:
giornate e classifiche dell'anno finito restano lì (storico). Le coppe a
eliminazione avanzano da sole a fine turno (`services/knockout.py`).

## Test

```
python manage.py collectstatic --noinput   # serve una volta: i template usano il manifest
python manage.py test auctions
```

Le leghe di prova (Supervisor → Prove, `services/demo.py`, `League.created_via = "demo"`)
simulano ogni tipo di mercato fino alla fase scelta, con le mosse fatte dagli
stessi servizi delle pagine: un tipo di mercato nuovo si aggiunge anche lì
(`KINDS`) e in `test_demo.py`.

`test_e2e_buste.py` prova il mercato a buste dall'inizio alla fine dagli stessi
indirizzi delle pagine (wizard con import delle rose, inviti, lista, buste,
chiusura dello scheduler, spoglio, conferme, scadenza, verbale): chi cambia un
passo del mercato la tiene verde.
