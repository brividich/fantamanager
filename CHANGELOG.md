# Changelog

Una sezione per versione, la più recente in cima. Le versioni seguono il
[versionamento semantico](https://semver.org/lang/it/): `X.Y.Z`, dove `X`
cambia quando serve fare qualcosa a mano per aggiornare, `Y` per le funzioni
nuove e `Z` per le correzioni.

Il numero vive in `liveauction/__init__.py` (`__version__`) e in
`packaging/installer.iss` (`MyAppVersion`): `ReleaseTests` controlla che
coincidano con l'ultima sezione qui sotto.

**Rilasciare una versione**: aggiorna i tre punti, poi
`git tag vX.Y.Z && git push origin vX.Y.Z`. Il workflow «Build and Publish
Docker Image» pubblica `ghcr.io/brividich/fantamanager:X.Y.Z` (e `:X.Y`,
`:latest`) solo dopo test verdi e un avvio di prova dell'immagine.

## [0.9.0] — da rilasciare

Prima versione numerata (prima l'etichetta era 1.2.0, senza rilasci).

### Contratti
- App, Squadra → Contratti: rinnovi, dadi da tirare, scadenze e registro in una
  pagina, anche senza una sessione Rinnovi aperta. La Partita avvisa quando c'è
  qualcosa da fare.
- Un breve filmato quando chi allena tira un dado: il presidente e il giocatore,
  con i colori della squadra, firmano o si salutano. Si salta con un tocco; i dadi
  tirati dall'admin non ce l'hanno.
- «Tira tutti» per i dadi degli acquisti (squadra o admin); la scommessa Under 21
  ha il suo tasto; l'admin può dichiarare i rinnovi per una squadra.
- Chiudendo il mercato Rinnovi, chi non era stato dichiarato finisce nel registro
  come non rinnovato e conta nel bonus del tetto per i giocatori persi.

### Formazioni da un testo
- Giornate → Formazioni → «Carica tutte le formazioni»: si incolla il testo
  copiato da Fantapazz o da WhatsApp (o si carica un file), si controlla e si
  salva per tutte le squadre. I giocatori si riconoscono dalle rose, un nome
  incerto non viene indovinato. La pagina della partita di Fantapazz si legge
  così com'è: ruolo e squadra distinguono gli omonimi.
- Una giornata passata vale con la rosa di allora: chi oggi è svincolato o in
  un'altra squadra viene schierato lo stesso, e la pagina lo dice prima di salvare.
  La rosa di oggi non cambia. Chi ha cambiato club o non è più nel listone si
  conferma con una spunta.
- Importare di nuovo le rose lascia i movimenti (chi arriva, chi parte) in
  Mercato → Movimenti; il primo carico no.
- Pulendo il listone non si cancella più chi è stato in una formazione.

### Calendario da un testo
- Competizioni → «Carica calendario»: si incolla il calendario copiato da
  Fantapazz e gli accoppiamenti prendono il posto di quelli creati dal programma.
  Le giornate già giocate portano anche totali e gol, così la classifica è subito
  giusta. Il calendario di adesso si può aprire come testo e correggere a mano.

### Albo d'oro
- Storico → «Vincitori degli anni passati»: l'admin scrive i titoli vinti prima
  di FantaManager (stagione, competizione, squadra), anche di squadre che non ci
  sono più. Entrano nell'albo d'oro e nei titoli della classifica di sempre.

### Voti dal file
- Giornate → Voti: un tasto apre la pagina dei voti di Fantapazz, il file
  scaricato si trascina sulla pagina (o si sceglie dal telefono) e si carica da
  solo. Si può rifare dopo ogni partita.
- Finché mancano squadre la giornata resta in corso: chi non ha ancora giocato
  è «da giocare» e non viene sostituito, classifiche e coppe aspettano. Si chiude
  da sola quando ci sono i voti di tutte, o con «Chiudi la giornata».
- Si sceglie la redazione da usare se il file ne contiene più d'una; un file di
  un'altra giornata viene fermato; i nomi non trovati nel listone sono elencati.
- Voti al quarto di punto (6,25) tenuti per intero; ammonizioni ed espulsioni
  lette anche dai vecchi .xls.

### Regolamento
- Impostazioni lega → Regolamento: il testo Lugnanese 2026/27 a confronto con le
  regole della lega. Si vedono solo le voci diverse, si scelgono e si applicano
  con un tasto; ognuna si può sempre cambiare a mano nella sua pagina.
- Regole di punteggio: gol vittoria e gol pareggio (segnati a mano in Voti),
  riserve in panchina che contano per ruolo, ordine della classifica a pari punti
  (anche fantapunti prima della differenza reti). Modulo 3-6-1.
- Coppa a eliminazione dalla classifica: le prime 8 dopo la giornata scelta, il
  tabellone esce da solo; finale a partita secca.
- Penalità in classifica, scritte a mano in Competizioni.
- Coppe europee: un solo passaggio in Nuova Competizione crea il girone a 8, la
  Champions e l'Europa League coi premi del testo; i tabelloni escono da soli e
  l'anno dopo si qualificano le prime 8 del campionato.
- Decreto Salvacalcio: gli importi di partenza sono quelli del regolamento 2026.
  Una lega che non li ha mai scritti usa i nuovi dal prossimo Decreto.

### Corretto
- La classifica usata per tetto salariale, Decreto e ordine dei waiver è quella
  del campionato: prima sommava anche le partite delle coppe.
- «Chiudi la giornata» tocca solo la stagione in corso: prima ricalcolava anche
  la giornata con lo stesso numero degli anni passati. Una giornata senza voti
  non si chiude più a zero sopra i punteggi scritti a mano.
- Punteggi scritti a mano su una giornata in corso: la coppa avanza.
- Buste: allo spareggio, una squadra che deve ancora scegliere chi esce non
  viene più scartata per «rosa piena».

### Aspetto
- App e console rifatte come un album di figurine: rosa, svincolati e listone
  sono figurine con la maglia, i posti liberi si vedono vuoti; carattere più
  grande in tutte le pagine.
- Ogni squadra ha i suoi colori: li sceglie chi la allena in Profilo (o l'admin
  dalla Scheda della squadra) e la testata dell'app li indossa.
- App: quattro voci in basso (Partita, Squadra, Mercato, Lega) con le pagine
  di ognuna in alto; la Partita mostra la formazione in campo.
- Console: menu a sinistra con i numeretti di quello che aspetta, e «La
  settimana» come prima pagina (giornata, partite, rose, da sistemare), la
  stessa nella Regia dell'app.
- Home con la prossima sfida e la classifica, Live a tabellino con le due
  squadre affiancate sul computer, Lega con la classifica vera (punti e ultime
  partite) e i premi di giornata.
- Formazione a figurine: un tocco su chi esce e uno su chi entra; il tasto
  Salva resta sempre in vista e avvisa se ci sono modifiche non salvate.
- Contratti: i tre momenti dell'anno in alto, le squadre da aprire e i giocatori
  come figurine con la scadenza e il dado da tirare.
- Impostazioni lega con l'indice a lato; Stagione a tre passi; Importa a passi
  numerati; Riepilogo con i file da scaricare in cima.
- Asta live: la regia ha il giocatore in grande a sinistra e squadre, attività e
  annunci a destra; nella pagina delle offerte ogni tasto dice a quanto si
  arriva («+2, a 28 FM»).
- Supervisor con il suo menu a sinistra e gli utenti in un elenco leggibile
  anche dal telefono.
- «Nuova asta» nella console: i dati della lega scelta compaiono di nuovo
  appena si apre la pagina.

### Giornata
- Storico e Battle Royale non vanno più in errore dopo la prima giornata
  calcolata.
- Un titolare ceduto dopo il salvataggio non lascia più la squadra in dieci:
  entra la panchina, e Home e Formazione avvisano di scegliere chi gioca.
- Mantra: dalla panchina entra solo chi può stare in quel posto del modulo.
- La formazione dell'avversario si vede solo quando la giornata parte. Chi la
  vuole pubblica lo sceglie in Impostazioni lega.
- Le giornate già calcolate tengono il loro punteggio.

### Sicurezza
- «Collega account» non collega né modifica account di altri (superuser,
  staff, presidenti di altre leghe, iscritti che non giocano nelle tue leghe).
- Un solo `fmEsc` per i dati del server nell'HTML; Content-Security-Policy
  minima su ogni pagina.
- I link nelle email partono da `FM_SITE_URL`, mai dall'Host della richiesta.
- Compose: porta su `127.0.0.1`, `DJANGO_BEHIND_PROXY` spento di default,
  `DJANGO_ALLOWED_HOSTS` obbligatoria, niente origini CSRF con `*`.
- Asta in sala: azioni del PC solo sull'app desktop, indirizzi pubblici,
  tetti su risposta, squadre, giocatori e registro; indirizzo live solo
  `*.trycloudflare.com`.
- Excel «bomba» rifiutato prima di aprirlo; PIN della regia bloccato per
  client, non per tutti.

### Asta live
- Lo scheduler lascia i lotti al ticker della sala quando è vivo (battito
  `Auction.ticker_seen_at`); senza ticker chiude con un margine di 3 s.

### Installazione
- Watchtower funziona anche con Docker 29: `docker-compose.ghcr.yml` usa
  `nickfedor/watchtower`, il seguito mantenuto di `containrrr/watchtower`
  (fermo al 2023, rifiutato da Docker 29 con «client version 1.25 is too
  old»). Sul server: copia il file nuovo e
  `docker compose -f docker-compose.ghcr.yml up -d watchtower` (DOCKER.md).

### Lega
- **Squadre doppie**: la pagina Squadre segnala le coppie con lo stesso nome
  scritto in modo diverso e, dalla Scheda, **Unisci a un'altra squadra** sposta
  giocatori, account e movimenti su quella che resta (budget a scelta).
  L'import delle rose riconosce «SLAVIA VIA FONDA» e «Slavia Viafonda» come la
  stessa squadra invece di crearne una nuova.
- **Ricerca nella lega**: «Cerca o salta a…» (Ctrl+K) della console e il nuovo
  Cerca dell'app (Altro) trovano calciatori, squadre, competizioni, mercati e
  aste della lega, non solo le pagine.
- **Tabellone budget**: per ogni squadra budget a disposizione, tetto
  iniziale, tetto spendibile e totale spesa, con le voci della stagione
  (mercato estivo e invernale, scambi, Decreto, premi, extra cap, crediti a
  mano) e ogni movimento datato, come il foglio Excel della lega. Lo vedono
  tutti (app: Lega → Tabellone budget; console: Stagione e storico), si
  aggiorna da solo; chi gestisce la lega corregge i crediti con un motivo.
- **Decreto Salvacalcio invernale ed estivo a scelta**, indipendenti dal
  tetto, con «Assegna ora»; tabelle predefinite del regolamento attuale
  (metà 100…400, fine 400…1200 + 350/200/100/50 €).
- **Premi delle competizioni** (Coppa, Champions, Supercoppa, Miglior
  punteggio…): fantamilioni ed euro per posizione, classifica proposta dalla
  competizione, assegnati una volta e visibili nel tabellone.
- Listone senza doppioni: l'import delle rose e del listone riconosce il club
  anche scritto come nell'anagrafica («AC Milan», «AS Roma», «Hellas
  Verona»), così «Pulisic» in rosa non resta anche come «C. Pulisic»
  svincolato. I doppioni già nel database si tolgono con «Togli i doppioni»
  nel Listone (e da soli all'aggiornamento dell'anagrafica).
- Import del listone in una sola transazione (sul NAS non va più in 504), uno
  alla volta per lega (chi riprova non lo raddoppia) e senza i giocatori senza
  club di Serie A (estero, svincolati del file Fantapazz).
- **Due account per una squadra**: nella pagina Squadre (console e app),
  in «Gestisci account», il **secondo allenatore** si crea, si collega o
  riceve il suo link, che vale una volta. Chi si è registrato da solo e non
  ha squadra nella lega si **invita per nome utente o email**: trova l'invito
  nell'app (e per email) e diventa allenatore in seconda quando accetta.
  Ognuno entra con la sua password e
  guida la squadra (formazione, offerte, buste, scambi). Il link d'invito e
  il codice della squadra collegano solo il primo account.
- Nuova pagina **Impostazioni lega**, in console (barra in alto) e nell'app
  (Regia, menu e Altro): tutte le regole di una lega in un posto, crediti,
  sistema di gioco, rosa, scambi, contratti e tetto si cambiano lì; mercati,
  periodi degli scambi, punteggi e voto base, competizioni, squadre e listone
  sono riassunti com'è adesso, col link alla loro pagina; co-admin.
- Le **rose** della lega anche nell'app: la scheda Rose della Regia è lo
  stesso pannello della Dashboard della console (una squadra o tutte,
  reparti, posti liberi, Assegna, Svincola, Crediti), e dopo un'azione si
  torna sulla stessa squadra.
- La versione dice anche la build: commit e data dell'immagine Docker in
  app → Altro e accanto alla versione nella console, così si vede se il
  server si è aggiornato.

### Mercato
- App da PC: la Rosa non mette più in riga titolo, griglia e piè di pagina
  (un `<div>` non chiuso: nomi tagliati e barre di scorrimento); la pagina
  Mercato scorre (prima su PC era alta quanto la finestra e il resto non si
  raggiungeva); le pagine a schermo intero che non ci stanno scorrono.
- Buste col taglio nella busta: se lo stesso giocatore da tagliare è indicato
  in due buste vinte, la seconda non si perde più quando il taglio serviva
  (pari ruolo obbligatorio o rosa piena): il giocatore si assegna e chi esce,
  di pari ruolo, si sceglie dopo lo spoglio (dall'app la squadra, o l'admin
  dalla sessione). Si perde solo se non c'è un altro pari ruolo che possa uscire.
- Mercato da PC: chi entra da computer con la sua squadra trova nel portale
  «La tua squadra» con il mercato aperto («Consegna le buste»), rosa e
  formazione; l'admin che gioca anche lui trova nella pagina della sessione
  (console e app) «Consegna le tue buste», che apre la pagina Mercato con la
  sua squadra.
- Buste con chi esce scelto dopo lo spoglio: la lista «Chi lasceresti andare»
  può essere facoltativa (predefinito nel wizard «Nuovo Mercato», si cambia
  nelle regole della sessione). Le buste partono senza lista e chi esce si
  sceglie solo per i giocatori vinti; la lista, se c'è, è la proposta già
  pronta alla conferma. Le sessioni esistenti la chiedono come prima.
- Verbale di spoglio (PDF e CSV, console e app): nuovo «Allegato A» con ogni
  singola offerta, giocatore per giocatore, con l'orario di consegna al
  millesimo di secondo e il distacco dalla prima offerta; evidenziate le
  offerte a pari importo, dove l'orario può decidere. Visibile solo dopo lo
  spoglio. Corretta la data di spoglio, che restava «In corso».
- Report di mercato da stampare o scaricare (PDF e CSV), dalla console e
  dall'app delle squadre: **registro dell'asta live** (ogni rilancio di ogni
  lotto con l'orario al millesimo, i secondi rimasti al timer, i rilanci
  rifiutati col motivo e le buste di spareggio), **report degli scambi** (chi
  cede cosa, tempi di risposta e di ratifica, bilancio per squadra) e
  **report di mercato della stagione** (ogni movimento squadra per squadra
  con la spesa netta progressiva).
- Buste: a consegna chiusa, appena l'admin guarda le offerte, «Pareggi in
  vista» dice quali giocatori finirebbero in parità e cosa farà la regola
  (con «vince chi ha offerto prima»: chi vince, con orari e distacco).
- Fra gli svincolati non compare più chi non è nel listone: chi è sparito
  dal listone caricato (anche senza «Rimuovi svincolati non più in lista»),
  chi è uscito dalla Serie A nel listone generale e chi è stato perso con la
  cessione all'estero, anche dopo lo svincolo. Non si compra (buste, mercato
  libero, waiver, asta) e torna se ricompare in un listone. Nella scheda
  Listone di Calciatori lo stato «Fuori listone» li mostra all'admin.
- Asta live: un lotto uscito dal listone mentre è sul banco non accetta più
  rilanci né buste; «indietro» e «salta al ruolo» non lo riportano sul
  banco, «rimanda» lo toglie dalla coda e il «prossimo» annunciato lo salta.
  Le code fatte prima dell'aggiornamento vengono ripulite.

### Barra e squadre
- Le voci della barra della console hanno il nome della pagina a cui portano:
  «Lega», «Impostazioni lega», «Giornate e voti», «Leghe e salvataggi»
  (prima «Configurazione», con dentro i salvataggi: spariscono «Carica
  sessione» e «Riprendi sessione»), «Portale». Unite «Stagione e storico» e
  «Importa ed esporta», con le schede in pagina. Stessi nomi negli Strumenti
  della Regia e nel menu dell'app.
- Una squadra creata per sbaglio si elimina dalla sua Scheda (pagina
  Squadre): i giocatori tornano svincolati; una squadra che ha già giocato,
  offerto o scambiato resta.

### Tema chiaro e scuro
- Il tema chiaro copre tutta la console e tutta l'app (prima solo la cornice
  dell'app: molte schede restavano scure o con testi bianchi sul bianco).
- «Tema» con tre scelte, Scuro, Chiaro e Automatico (come il dispositivo), in
  «Il mio account» (console e app) e in Altro; scorciatoia ☀/☾ nella barra
  della console e nel menu dell'app. Anche il colore della barra del telefono
  e i controlli nativi (menu a tendina, date) seguono il tema.
- Il maxischermo resta scuro.

### Backup e ripristino
- Su PostgreSQL (NAS, Docker) il Supervisor ripristina un backup dal browser:
  prima salva lo stato attuale, poi ripristina tutto in una transazione.
  Chi ripristina resta collegato anche se la copia è di prima del suo login.
- Su PostgreSQL «Crea Snapshot» non dice più «completato con successo:
  .richiesta»: dice che il dump è chiesto al servizio `backup`, mostra la
  richiesta in attesa finché il file non compare in elenco (la pagina si
  aggiorna da sola) e, se il servizio non risponde, è fermo o il `pg_dump`
  non riesce, lo dice con cosa fare. Il servizio `backup` del compose lascia
  un battito (`.servizio`) e l'errore dell'ultimo dump (`.errore`) in
  `./backups`, e una richiesta non riuscita resta in attesa: per averli,
  aggiorna il `docker-compose.yml`.

### Rilascio
- L'immagine Docker si pubblica solo dopo test verdi e un avvio di prova
  (`/healthz/`, `check --deploy`); tag `:main`, `:sha-…`, `:X.Y.Z`.
