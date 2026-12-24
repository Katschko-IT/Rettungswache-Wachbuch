/*
 * 2048 deutsche Wörter für vorgeschlagene Passphrasen: 11 Bit je Wort.
 * Quelle: github.com/dys2p/wordlists-de (de-7776-v1, CC0/Unlicense/BSD-3), Auswahl 4 bis 7 Buchstaben.
 * Dieselbe Liste steht in der App (lib/crypto/passphrase_words.dart).
 */
(() => {
  "use strict";

  const words = `
aalen abbaden abbild abend abflug abfuhr abgang abgas abgibt abging abhob abitur abkam abkehr ablauf ablief
abluft abrieb abriss abruf abrupt absatz absicht absurd abtun abwahl abwurf abzug achsen achten acker adern
adler adrett advent affekt agenda agent ahnden ahnen ahnte ahnung akkord akteur alarm alben albern album algen
alias alibi allee allein allrad alltag allzu almosen amboss ampel amsel amten analog ananas anbot anflug angabe
angeln angibt angst anhand anhieb anhob ankam anlief anmut anonym anorak anpfiff anrief ansah ansatz anteil
antik antrag anwalt anzahl anzog anzug appell april arbeit areal arena arglos armer armut aromen arten artig
arznei asche askese aspekt atelier atlas atmen atmung attest aufbau aufhob aufkam aufruf auftun augen august
auskam auszog autark autor backen backt baden badet bagger bahnen bahnhof bahnt balken balkon ballen ballon
balsam bambus banal banden bangen banken bannen bares barsch basen batzen bauamt bauch bauen bauer bauhof beben
bebte becher bedarf beehrt beengt beeren befahl befund begibt beide beige beinah beinen beirat beirren bekam
belag bellt benahm benimm bequem berben bergab bergen beruhen besang besen besser besten beugen beugt beulen
beute bevor beweis bezirk bezog bezug bieder biegen biegt bienen biest bieten bilden bildt binden biogas birgt
birnen bisher bison bissig bitten blasen blass blatt blind blumen blumig blusen bockig bogen bohren boiler bojen
bolzen bonus boomen boomt boote borgen boshaft bosse boten boxen boxte braten brauch brauen braun braut bricht
briefe brote bruder buche bucht buden buhlen bullen bunker burgen busse campen chatten chemie clever clown couch
covern cremig dabei dackel daheim daher dahin damen damit dampf danach danken dankt dannen daran darauf darben
darfst darin darum dasein datei daten dates datum dauer daumen davon davor decken defekt deftig degen dehnen
dehnt deich deine dekan dekret delfin dellen demut denen denken denkt depot derart derzeit deuten dezent dialog
dienen dient diese diffus dinge dingo diplom direkt disput distel divers dohle doktor dolch dornen dortig dozent
draht drama dramen dreck drehen dreht dreieck drohen droht dubios ducken duckt duell duett duften duktus dulden
dumpf dunkel durst duzen ebenso ebnen echsen echten ecken eckig effekt ehren ehrte ehrung eiern eifrig eigelb
eigen eigne eilte eilzug einbog einfach einige einlud einmal einrad einsam einzog eisen eisern eisig eistee
eitel eklat eklig elche elfmal embargo emblem emsig enden endet endlos endung engel engste enkel enorm enten
entern entkam entlud entzug epilog episch erben erbgut erbost erbsen erbten erden erdgas erdig ereilen eremit
erfolg ergibt erging ergoss erlitt ernst ernten ertrag erwogen essen essig etage ethik etwas eulen eurem euren
eurer euter exakt examen exkurs export extern extra extrem exzess faden fahren faible faken fakten faktor falken
falter famos fanal fanden fangen farben farbig farmen fassen fasten faucht faulen fauna faust faxen fazit federn
fegen fegten fehden fehlen feiern feigen feilen feilt felgen felsen fenster ferien ferkel fernab fertig fetzen
fetzig feucht feurig fieber fielen filmt filter filzen findig fingen finken finte firma firmen fiskus flach
flanke flaute flegel flehen fleht flink flogen flohen flora flott fluchen fluor fluss fluten folgen folgt folien
formel formt fortan fotos fracht fragen fragil fragst fragt fratze frech freie freuen freut frevel frisch frisst
frist frisur frohe froren frosch frost frucht frust fuchs fugen fuhren funde fundus funken funkt furche furios
furor futsch futter gabel gaben gaffen gagen galant galen galgen galle galopp garage garant garen garten gassen
gaukeln gaumen geben geber gebiss gebot geboxt geburt gecko gedeck geehrt geeilt geerbt gefaxt gefegt gefehlt
gegen gegner gehalt gehege gehen gehirn gehst gehweg geier geigen geist geizen geizig geizt gejagt geklebt
gelage gelebt gelee gelenk gelten gemahl gemalt gemein gemixt gemsen genau genehm genesen genial genick genie
genom genug genuss gepard gerade gerast gerede gerne geruch gesagt gesaugt gesell geste gesuch gesund getagt
getan getier getobt gewagt gewand gewebe gewinn gezeugt gibts gicht giebel gierig giert giftig gigant gingen
gipfel gischt gitter glanz glaser glasig glasur glatt glatze gleich gleis global globus glotz gnade gockel
golden golfen gondel gotik graben grade grafen grafik granit grasen gratis grill grips groll grotte grube gruppe
gurgel gurken gurte guttun haare haben habgier hacken hafen hafer haften hagel hager haken hakte halbe halde
halfen hallen hallt halme hammer handel hangar hantel happig harfe harren harsch hasen hasten hastig hatten
hauch hauen hauer haufen hebel heben hebung hecht hecken heften heftig hegen heilen heilt heirat heiter heizen
heizt hektar hektik helfen helft helium hellt helme hemden hemmen hemmnis hemmt hengst herab herauf herben
herbst herde herein hergab hering herren herum hervor hetzen hetzt heulen heult heute hiebe hielt hieran hierin
hierzu hiesig hieven hievt hilfen hilft himmel hinab hinauf hinein hingen hinken hinkt hinten hinzog hinzu
hippen hippie hirsch hirse hirte hissen hitze hitzig hobel hoben hocken hockt hoffen hofft hohen holen holst
holten hopfen hormon hosen hotel hufen human hummel humor hunger hupen hurtig huschen husten hymne hypen ideell
idole ihnen iltis imbiss imker immens immer immun impfen impuls indiz infekt ingwer innig innung insekt insel
intakt intim ironie irreal irren irrer irrten irrtum irrweg jacht jacken jagen jagten jaguar jahre jammer januar
jargon jauche jawohl jawort jeden jedoch jemals jemand jenen jetzt jobben jodeln joggen joggt jubel jucken juckt
jugend jungen juror kabel kabine kaffee kaiman kajak kakadu kakao kaktus kalium kamel kammer kanal kannen kannst
kannte kanon kantig kapern kappen kappt kapsel kaputt kapuze karate karpfen karten kassen kasten katzen kauen
kauern kaufen kauft kegeln kehle kehren kehrt keilen keimen keimt kekse kelch keller kennen kennst kennt kerben
kerne kernig kerzen ketten keule kicken kiefer kiesel kinder kippen kippt kittel klagen klagt klang klauen klaut
kleben klebt klein klient klima klinke klippe klonen klotz klubs kluft knabe knapp knarren knast knauf knebel
knecht kneten knien kniet knirps knoten koala kobra kochen kocht kodex kojen kokett komma kommen kommst kommt
kondor konfus konto kordel krachen kragen kraken kramen krampf kranz krass krater kraut kredit kreide kreis
kresse kreuz kritik kroch krokus kroll krone krude krumm kruste kuchen kufen kugel kulant kultur kumpan kumpel
kunden kundig kunst kupfer kuppe kurios kurort kurse kurven kuvert labeln laben labil lachen lachs lacht lacke
laden ladung lagen lager lahmen lahmt lakai laken lampen landen lanze lappen larven lassen lasst lasten latent
latten laube lauch laufen launig laute lawinen leben leber lebst lebten lecken leckt ledig leeren legen legten
leguan lehne lehnt lehren leiden leihen leiht leimen leinen leise leiten lektor lenken lenkt lerche lernen lernt
lesart lesbar lesen leser lesung leute lider lieben liebt lieder liefen liege liegt liehen liest linden linken
links listen loben lobten locher locken lockt lodern logbuch logen logik lohnen lohnt lokal losen losung loten
lotsen loyal luchs luftig lumpen lunge lunte lustig luxus lyrik machen machst macht madig magen magie magma
mahlen mahlt mahnen mahnt mailen malen maler mammut mango mantel marder marge marken markt marode marsch masken
massen masten matten median medien medium meiden meinen melden melken melodie melone mental mentor merken merkt
messen metall mieden miene mieten milan milieu mimik minus minze misst mittag mitten mittig mixen mixer mixtur
model modem modern modus mogeln molch mollig moment monat monster montag moped morgen morgig morsch morsen motor
motten motto muffel muffig mulden mulmig munter murren murrt museen museum muskel musst muster mutig mutlos
mutter nacht nacken nackt nadel nagel nagen nahen nahezu nahmen namen nannte narben narren narrte nasen natter
natur nebel neben neblig neffen nehmen nehmt neider neigen neigt nektar nennen nennt nerven nervig nervt nester
nette netto netze neubau neuer neujahr nickel nickt nieder nieren nieten nimmst nimmt nippen nobel norden normen
notar noten nullen nummer nutria nutzen nutzt oasen obacht obdach oberen obhut obigen objekt oblag oboen obskur
obwohl ochsen offen oftmals ohren oliven opern opfer optik option orbit orcas orden ordnen orgel orten ortet
ortung osten otter outen ovale paare packen paket palmen panda panik panne papier pappen parade parken passen
passt patzer patzt pause pavian pedal pegel peilen peilt pelle pelze pendel penibel pensum perlen person pfade
pfahl pfand pferde pfiff pflug pfoten pfund phasen physik pickt pikant pillen pilze pinsel pirat piste pixeln
pizza pizzen plagen plagt plakat planen plant pleite plenum plural pochen pocht pocken podest podien podium
poesie poeten pokal pollen poppig popsong poren posen posse posten pracht prall praxen praxis preis privat
proben probt profan prolog prompt prost prunk pudel puder pulle pulver pumpen pumpt punsch pusten puten putzen
putzig putzt pyjama qualen qualm quark quast queren quert quillt rabatt raben rabiat radar radau radeln radio
radius radweg rammen rammt rampen ranken rankt rappen rasant rasch rasen raser raspel rasten rasur raten rathaus
ratlos ratsam ratten raufen raunen raunt raupen rausch raven rebel rechen recken reckt reden redet regal regeln
regie reglos regnen regte regung reiben reibt reich reifen reift reiher reiht reihum reime reimt reisen reist
reiten reitz reizen reizt rekord relief relikt rennen rennt rente report reptil rester retten revier rezept
richten rieben riefen riesig rinde ringen ringt rinnen risse ritten ritzen robben roben robust rochen rodeln
roden rodung rohbau rohre rollen roman rosen rosig rosten rostig rotor rudel ruder rufen ruhen ruhig ruinen
runden rundum runter rupfen ruppig ruten sachte safran saftig sagst sagte sahen sahne salat salbe saloon salopp
salzen salzig samen samtig sanden sanft sangen sattel sauber sauer saugen saugt sauna saunen sausen schakal
scham scheu schmal schob schon schuhe schule schund schutt sechs seeweg segeln segen sehen sehnen sehnt seicht
seide seife seile seiten sektor selber selten semmel senden senken sense sensor serum server sessel setzen
seufzen sichel sieben siegen siehst sieht signal simpel singen singt sinken sinkt sinnen sitte sitzen sitzt
skala skalen skaten skript sobald socken soeben sofern sofort sogar sohlen sollen sommer sonnen sonnig sonst
sorten soviel sowas soweit sowie sowohl spagat sparen spaten specht speck sperren spesen spinat sporen sport
spreu spruch sprung spuken spuren sputen stabil stadt stahl stamm stark statik staub stauen stehen steht steif
steil stemmen steppe steril stetig stich stiel stier stift stirn stock stoff stolz storch strahl stramm strand
streng strich stroh strom stuben stufen stuhl stumm stumpf stunk sturm sturz subtil suchen sucht summen summt
sumpf super suppen surfen surft symbol system tacker tadel tafel tagen tagung tagwerk takten talent tango tanken
tankt tante tanzen tapfer tapir tarnen tarnt tassen tasten tattoo tauben teich teilen teint teller termin testen
teuer texten textil textur thema themen ticken tiefen tiger tilgen tippen titan toben tonart tonlage tonnen
topfit toppen torten tosend total touren traben tracht trafen tragen tragik trapez trasse traten trauen traufe
trend tresen tresor treten treue trial trieb triest trifft trist tritt trost trott trotz trubel trugen truhe
tugend tukan tulpen tumult tundra tunnel tupfen turnen turnier turnt turnus tusche typus ufern uhren umfang
umfeld umgang umgibt umging umhang umher umhin umland umriss umsatz umweht umzog umzug uncool unecht unfair
unfug ungern ungut unheil unhold unikat unklar unklug unmut unrat unrecht unreif unser unsinn unten unwahr
unwohl unzahl unzeit uralt urform urlaub urnen urteil urwald vakant vakuum vater verbal verben vergab verzug
video villa villen viren visier vision visite visuell vogel vokal voraus vordem vorher vorhof vorhut vorkam
vorne vorort vorsah vortag vorweg vulkan waage waben wachen wacht wacklig waden wagen waggon wagten wahlen
wahren wahrt walten walzen wandel wangen wanken wankt wannen wappen waran warben waren warfen warnen warnt warst
warten warum warzen wasser waten weben wecken weckt wedel weder wegen wehen wehmut wehren wehten wehtun weich
weiden weiht weilen weilt weinen weise weist weitab weiten weizen welken wellen welpen wenden wendig wenig
werben werden werfen werft werken werten wesen weshalb wespen westen wetten wichen widder widmen wiegen wiegt
wiesen wieso willen willst wimpel winden windig winkt winter winzer winzig wipfel wippen wippt wirbel wirbt
wirft wirken wirkt wirren wirst wisent wissen wisst witze witzig wobei wochen wogen woher wohin wohle wohlig
wohnen wohnt wolken wolkig wolle wollust womit wonach wonnen woran worauf worden worin worte worum wovon wovor
wucher wuchs wucht wunsch wurde wurmt wurzel wuseln wusste yacht yuppie zacken zackig zahlen zahlt zahmen zander
zange zanken zapfen zapft zarte zauber zebra zeche zecken zehen zehren zehrt zeigen zeigt zeilen zeitig zellen
zelten zenit zerrt zettel zeugen zicken zickig ziegen ziehen zieht zielen zielt zierde zieren ziert ziesel
ziffer zimmer zinken zipfel zirkel zitat zocken zoffen zogen zollen zombie zonen zoomen zornig zuber zubrot
zucht zucken zuckt zudem zuerst zufall zufuhr zugabe zugang zugibt zuging zugute zuhauf zukauf zulauf zumal
zunahm zunft zunge zupfen zupft zurief zuruf zusah zusatz zutun zuviel zuvor zuwege zuzug zwang zweig zweit
zwerge zwirn zyklen zyklus
`.trim().split(/\s+/);

  if (typeof module === "object" && module.exports) {
    module.exports = words;
  } else {
    window.StaffetaWords = words;
  }
})();
