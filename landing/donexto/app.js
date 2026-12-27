const strings = {
  es: {
    nav_how: "Cómo funciona",
    nav_app: "Abrir app",
    lang_label: "Idioma",
    kicker: "Casos reales de tu correo",
    hero_title: "Que no se te escape nada importante",
    hero_tagline: "Donexto detecta los casos reales de tu correo.",
    hero_lede: "Cobros bancarios, pedidos, alertas de seguridad, citas, documentos y mensajes importantes de familia o trabajo: Donexto los encuentra y te los presenta como casos claros, sin modificar ni borrar nada de tu buzón original.",
    cta_app: "Entrar a Donexto",
    cta_app2: "Probar la app",
    cta_app3: "Abrir la app",
    cta_install: "📲 Instalar la app",
    cta_android: "🤖 Instalar en Android",
    cta_mail: "support@donexto.com",
    trust_1: "Solo lectura: tu buzón original queda intacto",
    trust_2: "Funciona con Gmail, Yahoo y Outlook",
    trust_3: "Android, Huawei, iPhone, Windows y web",
    video_title: "Donexto en 40 segundos",
    video_lede: "Se dice Do-NEX-to. Conoce la marca y cómo funciona.",
    video_caption: "Imágenes de marca. El clip con voz se publica cuando esté listo.",
    story_play: "Reproducir",
    story_pause: "Pausar",
    story_prev: "Anterior",
    story_next: "Siguiente",
    story_vo_toggle: "Guion (voz en off)",
    story_vo_full:
      "Donexto. Do Next To… Atención sobre tu correo personal. Lo que pide acción sube; la oferta espera. Outlook en Microsoft; Gmail en Google; Yahoo e iCloud con contraseña de app. Confirmas, autorizas la lectura y ves qué sigue. app.donexto.com",
    price_title: 'Precio claro',
    price_lede: 'Prueba gratis de 3 días (próximamente). Después, un plan mensual o anual.',
    price_plan_t: 'Plan mensual: US$19.99 / €19.99',
    price_plan_p: 'Lo que cuestan 4 cafés latte al mes (uno por semana, unos US$26), con descuento a US$19.99. Cancelas cuando quieras. Al terminar la prueba no se cobra nada, a menos que contrates el plan.',
    price_annual_t: 'Plan anual: US$175.99 / €175.99',
    price_annual_p: 'Lo que cuestan 3 cafés latte al mes, más 1 mes gratis: unos 26.7% menos que pagar 12 meses del plan mensual (US$239.88).',
    price_import_t: 'Cuánto correo traemos al empezar',
    price_import_p: 'Plan mensual: los últimos 90 días de tu correo. Plan anual: los últimos 6 meses.',
    price_fx_t: '¿Por qué veo otra moneda?',
    price_fx_p: 'Te mostramos el precio convertido a la moneda de tu país, detectado por tu conexión, como referencia aproximada. El cobro real es en dólares (USD) en el continente americano y en euros (EUR) en la Unión Europea y el resto del mundo. Tu banco puede aplicar su propio tipo de cambio y comisiones. Los pagos los procesa nuestro procesador de pagos, que también calcula los impuestos.',
    how_title: "Cómo funciona",
    how_1_t: "Conecta tu correo",
    how_1_p: "Conecta tu Gmail, Yahoo u Outlook de forma segura. Donexto solo lee tu buzón original.",
    how_2_t: "Donexto detecta tus casos",
    how_2_p: "Donexto analiza tu correo y detecta tus casos reales: cobros, pedidos, seguridad, citas, documentos y familia.",
    how_3_t: "Revisas y decides",
    how_3_p: "Revisas tus casos, decides qué hacer y sigues tu día tranquilo. Tu buzón original no se modifica ni se borra.",
    wait_title: "Empieza con tu correo",
    wait_lede:
      "La app está en app.donexto.com. Escribimos desde support@donexto.com.",
    or_wait: "O déjanos un mensaje",
    label_name: "Nombre",
    label_email: "Correo",
    label_country: "País",
    label_message: "Mensaje",
    ph_name: "Alex",
    ph_email: "tu@correo.com",
    ph_message: "Cuéntanos en qué podemos ayudarte",
    opt_us: "Estados Unidos",
    opt_mx: "México",
    opt_other: "Otro",
    btn_join: "Enviar",
    btn_sending: "Enviando…",
    form_note: "Llega a support@donexto.com. No vendemos listas.",
    form_ok: "Listo. Recibimos tu mensaje.",
    form_err: "Escribe un correo válido.",
    form_msg_err: "Escribe un mensaje.",
    form_send_err: "No se pudo enviar. Escríbenos a",
    social_title: "Canal",
    foot_tag: "Do Next To…",
    nav_help: "En qué te ayuda",
    nav_alerts: "Cómo te avisa",
    nav_devices: "Dispositivos",
    cta_how: "Ver cómo funciona",
    board_title: "Tus casos de hoy",
    board_sub: "Ejemplo",
    board_1_from: "Banco",
    board_1_txt: "Cargo con tarjeta · $1,280.00",
    board_2_from: "Tienda en línea",
    board_2_txt: "Tu paquete va en camino · llega mañana",
    board_3_from: "Seguridad",
    board_3_txt: "Inicio de sesión nuevo · hace 12 min",
    board_4_from: "Salud",
    board_4_txt: "Cita de laboratorio confirmada",
    board_5_from: "Escuela",
    board_5_txt: "Junta de padres · jueves 8:00",
    help_title: "En qué te ayuda",
    help_lede: "Donexto convierte los correos que sí importan en casos claros y accionables, para que sepas qué pasó y qué hacer.",
    help_1_t: "Un cargo del banco",
    help_1_mail: "«Compra con tu tarjeta por $1,280.00»",
    help_1_p: "Ves el cargo como un caso, con el banco y el monto, para confirmarlo o revisarlo a tiempo.",
    help_2_t: "Un paquete en camino",
    help_2_mail: "«Tu pedido fue enviado y llega mañana»",
    help_2_p: "Sabes qué viene, de qué tienda y cuándo llega, sin buscar entre decenas de correos.",
    help_3_t: "Un código o alerta de seguridad",
    help_3_mail: "«Nuevo inicio de sesión en tu cuenta»",
    help_3_p: "Los accesos nuevos, códigos y alertas de tus cuentas quedan a la vista para que reacciones rápido.",
    help_4_t: "Una cita o factura por vencer",
    help_4_mail: "«Tu factura vence el viernes»",
    help_4_p: "Citas, pagos y documentos con fecha se vuelven casos con su día, para que no se te pasen.",
    help_5_t: "Un correo importante de tu familia",
    help_5_mail: "«Junta de padres el jueves a las 8:00»",
    help_5_p: "Los mensajes de tu familia, la escuela o tu trabajo que piden respuesta no se pierden entre promociones.",
    help_6_t: "Tu buzón, intacto",
    help_6_p: "Donexto solo lee tu correo. No modifica, no envía y no borra nada de tu buzón original.",
    alerts_title: "Cómo te avisa",
    alerts_lede: "Tus casos aparecen ordenados en la app, y Donexto te avisa de los correos nuevos sin llenarte de avisos.",
    alerts_1_t: "Hoy",
    alerts_1_p: "El tablero Hoy reúne los casos que piden tu atención en el día.",
    alerts_2_t: "Pendientes",
    alerts_2_p: "Los casos que siguen abiertos hasta que los revisas y decides qué hacer.",
    alerts_3_t: "Agenda",
    alerts_3_p: "Citas, vencimientos y fechas importantes que vienen en tu correo.",
    alerts_4_t: "Notificaciones",
    alerts_4_p: "Te avisa cuando llega un correo nuevo importante. Durante tu primera descarga del historial no te bombardea.",
    how_lede: "Tres pasos y listo.",
    devices_title: "En qué dispositivos se instala",
    devices_lede: "Usa Donexto en tu celular o en tu computadora con la misma cuenta.",
    devices_1_t: "Android y Huawei",
    devices_1_p: "Instala la app oficial de Donexto para Android (APK) desde esta página.",
    devices_1_btn: "Instalar en Android",
    devices_1_apk: "Descargar APK",
    devices_2_t: "Web, Windows e iPhone",
    devices_2_p: "Entra de inmediato desde el navegador en app.donexto.com y agrégala a tu pantalla de inicio.",
    devices_2_btn: "Abrir app.donexto.com",
    devices_3_t: "Próximamente en tiendas",
    devices_3_p: "Donexto estará disponible en las tiendas oficiales:",
  },
  en: {
    nav_how: "How it works",
    nav_app: "Open app",
    lang_label: "Language",
    kicker: "Real cases from your email",
    hero_title: "Never miss anything important",
    hero_tagline: "Donexto finds the real cases in your email.",
    hero_lede: "Bank charges, orders, security alerts, appointments, documents and important messages from family or work: Donexto finds them and shows them to you as clear cases, without changing or deleting anything in your original mailbox.",
    cta_app: "Enter Donexto",
    cta_app2: "Try the app",
    cta_app3: "Open the app",
    cta_install: "📲 Install the app",
    cta_android: "🤖 Install on Android",
    cta_mail: "support@donexto.com",
    trust_1: "Read-only: your original mailbox stays untouched",
    trust_2: "Works with Gmail, Yahoo and Outlook",
    trust_3: "Android, Huawei, iPhone, Windows and web",
    video_title: "Donexto in 40 seconds",
    video_lede: "Say Do-NEX-to. Meet the brand and how it works.",
    video_caption: "Brand stills. Voiceover clip publishes when ready.",
    story_play: "Play",
    story_pause: "Pause",
    story_prev: "Back",
    story_next: "Next",
    story_vo_toggle: "Voiceover script",
    story_vo_full:
      "Donexto. Do Next To… Attention on personal email. What needs action rises; the offer waits. Outlook on Microsoft; Gmail on Google; Yahoo and iCloud with an app password. You confirm, authorize reading, and you see what to do next. app.donexto.com",
    price_title: 'Clear pricing',
    price_lede: '3-day free trial (coming soon). Then a monthly or annual plan.',
    price_plan_t: 'Monthly plan: US$19.99 / €19.99',
    price_plan_p: 'What 4 lattes cost a month (one a week, about US$26), discounted to US$19.99. Cancel anytime. When the trial ends nothing is charged unless you subscribe.',
    price_annual_t: 'Annual plan: US$175.99 / €175.99',
    price_annual_p: 'What 3 lattes cost a month, plus 1 month free: about 26.7% less than 12 months of the monthly plan (US$239.88).',
    price_import_t: 'How much email we bring in at the start',
    price_import_p: 'Monthly plan: the last 90 days of your email. Annual plan: the last 6 months.',
    price_fx_t: 'Why do I see another currency?',
    price_fx_p: "We show the price converted to your country's currency, detected from your connection, as an approximate reference. The actual charge is in US dollars (USD) in the Americas and in euros (EUR) in the European Union and the rest of the world. Your bank may apply its own exchange rate and fees. Payments are handled by our payment processor, which also calculates taxes.",
    how_title: "How it works",
    how_1_t: "Connect your email",
    how_1_p: "Connect your Gmail, Yahoo or Outlook securely. Donexto only reads your original mailbox.",
    how_2_t: "Donexto finds your cases",
    how_2_p: "Donexto analyzes your email and finds your real cases: charges, orders, security, appointments, documents and family.",
    how_3_t: "You review and decide",
    how_3_p: "You review your cases, decide what to do and carry on with your day. Your original mailbox is not changed or deleted.",
    wait_title: "Start with your email",
    wait_lede: "The app is at app.donexto.com. We write from support@donexto.com.",
    or_wait: "Or leave a message",
    label_name: "Name",
    label_email: "Email",
    label_country: "Country",
    label_message: "Message",
    ph_name: "Alex",
    ph_email: "you@email.com",
    ph_message: "Tell us how we can help",
    opt_us: "United States",
    opt_mx: "Mexico",
    opt_other: "Other",
    btn_join: "Send",
    btn_sending: "Sending…",
    form_note: "It goes to support@donexto.com. We don’t sell lists.",
    form_ok: "Sent. We received your message.",
    form_err: "Enter a valid email.",
    form_msg_err: "Write a message.",
    form_send_err: "Could not send. Email us at",
    social_title: "Channel",
    foot_tag: "Do Next To…",
    nav_help: "How it helps",
    nav_alerts: "How it alerts you",
    nav_devices: "Devices",
    cta_how: "See how it works",
    board_title: "Your cases today",
    board_sub: "Example",
    board_1_from: "Bank",
    board_1_txt: "Card charge · $1,280.00",
    board_2_from: "Online store",
    board_2_txt: "Your package is on its way · arrives tomorrow",
    board_3_from: "Security",
    board_3_txt: "New sign-in · 12 min ago",
    board_4_from: "Health",
    board_4_txt: "Lab appointment confirmed",
    board_5_from: "School",
    board_5_txt: "Parents' meeting · Thursday 8:00",
    help_title: "How it helps you",
    help_lede: "Donexto turns the emails that really matter into clear, actionable cases, so you know what happened and what to do.",
    help_1_t: "A bank charge",
    help_1_mail: "“Card purchase for $1,280.00”",
    help_1_p: "You see the charge as a case, with the bank and the amount, so you can confirm it or check it in time.",
    help_2_t: "A package on its way",
    help_2_mail: "“Your order has shipped and arrives tomorrow”",
    help_2_p: "You know what is coming, from which store and when it arrives, without searching through dozens of emails.",
    help_3_t: "A security code or alert",
    help_3_mail: "“New sign-in to your account”",
    help_3_p: "New sign-ins, codes and alerts for your accounts stay in view so you can react quickly.",
    help_4_t: "An appointment or a bill coming due",
    help_4_mail: "“Your bill is due on Friday”",
    help_4_p: "Appointments, payments and documents with a date become cases with their day, so they don't slip by.",
    help_5_t: "An important email from your family",
    help_5_mail: "“Parents' meeting on Thursday at 8:00”",
    help_5_p: "Messages from your family, school or work that need an answer don't get lost among promotions.",
    help_6_t: "Your mailbox, untouched",
    help_6_p: "Donexto only reads your email. It doesn't change, send or delete anything in your original mailbox.",
    alerts_title: "How it alerts you",
    alerts_lede: "Your cases appear organized in the app, and Donexto alerts you about new emails without flooding you.",
    alerts_1_t: "Today",
    alerts_1_p: "The Today board gathers the cases that need your attention during the day.",
    alerts_2_t: "Pending",
    alerts_2_p: "Cases that stay open until you review them and decide what to do.",
    alerts_3_t: "Agenda",
    alerts_3_p: "Appointments, due dates and important dates that arrive in your email.",
    alerts_4_t: "Notifications",
    alerts_4_p: "It alerts you when an important new email arrives. During your first download of past email it won't bombard you.",
    how_lede: "Three steps and you're done.",
    devices_title: "Where you can install it",
    devices_lede: "Use Donexto on your phone or your computer with the same account.",
    devices_1_t: "Android and Huawei",
    devices_1_p: "Install the official Donexto app for Android (APK) from this page.",
    devices_1_btn: "Install on Android",
    devices_1_apk: "Download APK",
    devices_2_t: "Web, Windows and iPhone",
    devices_2_p: "Start right away from your browser at app.donexto.com and add it to your home screen.",
    devices_2_btn: "Open app.donexto.com",
    devices_3_t: "Coming soon to stores",
    devices_3_p: "Donexto will be available in the official stores:",
  },
  fr: {
    nav_how: "Comment ça marche",
    nav_app: "Ouvrir l’app",
    lang_label: "Langue",
    kicker: "Les vrais dossiers de votre courrier",
    hero_title: "Ne manquez plus rien d’important",
    hero_tagline: "Donexto détecte les vrais dossiers de votre courrier.",
    hero_lede: "Prélèvements bancaires, commandes, alertes de sécurité, rendez-vous, documents et messages importants de la famille ou du travail : Donexto les trouve et vous les présente comme des dossiers clairs, sans modifier ni supprimer quoi que ce soit dans votre boîte d’origine.",
    cta_app: "Entrer dans Donexto",
    cta_app2: "Essayer l’app",
    cta_app3: "Ouvrir l’app",
    cta_install: "📲 Installer l’application",
    cta_android: "🤖 Installer sur Android",
    cta_mail: "support@donexto.com",
    trust_1: "Lecture seule : votre boîte d’origine reste intacte",
    trust_2: "Fonctionne avec Gmail, Yahoo et Outlook",
    trust_3: "Android, Huawei, iPhone, Windows et web",
    video_title: "Donexto en 40 secondes",
    video_lede: "On dit Do-NEX-to. Découvrez la marque et son fonctionnement.",
    video_caption: "Images de marque. Le clip avec voix sera publié quand il sera prêt.",
    story_play: "Lecture",
    story_pause: "Pause",
    story_prev: "Précédent",
    story_next: "Suivant",
    story_vo_toggle: "Script (voix off)",
    story_vo_full:
      "Donexto. Do Next To… Attention sur votre courrier personnel. Ce qui demande une action monte ; l’offre attend. Outlook chez Microsoft ; Gmail chez Google ; Yahoo et iCloud avec mot de passe d’app. Vous confirmez, autorisez la lecture et voyez la suite. app.donexto.com",
    price_title: 'Un prix clair',
    price_lede: 'Essai gratuit de 3 jours (bientôt). Ensuite, un abonnement mensuel ou annuel.',
    price_plan_t: 'Abonnement mensuel : 19,99 US$ / 19,99 €',
    price_plan_p: 'Le prix de 4 cafés latte par mois (un par semaine, environ 26 US$), réduit à 19,99. Résiliable à tout moment. À la fin de l’essai, rien n’est facturé sauf si vous vous abonnez.',
    price_annual_t: 'Abonnement annuel : 175,99 US$ / 175,99 €',
    price_annual_p: 'Le prix de 3 cafés latte par mois, plus 1 mois offert : environ 26,7 % de moins que 12 mois de l’abonnement mensuel (239,88 US$).',
    price_import_t: 'Combien de courrier nous importons au départ',
    price_import_p: 'Abonnement mensuel : les 90 derniers jours de votre courrier. Abonnement annuel : les 6 derniers mois.',
    price_fx_t: 'Pourquoi une autre devise ?',
    price_fx_p: 'Nous affichons le prix converti dans la devise de votre pays, détecté via votre connexion, à titre indicatif. Le paiement réel se fait en dollars (USD) sur le continent américain et en euros (EUR) dans l’Union européenne et le reste du monde. Votre banque peut appliquer son propre taux de change et ses frais. Les paiements sont traités par notre prestataire de paiement, qui calcule aussi les taxes.',
    how_title: "Comment ça marche",
    how_1_t: "Connectez votre courrier",
    how_1_p: "Connectez votre Gmail, Yahoo ou Outlook en toute sécurité. Donexto lit seulement votre boîte d’origine.",
    how_2_t: "Donexto détecte vos dossiers",
    how_2_p: "Donexto analyse votre courrier et détecte vos vrais dossiers : prélèvements, commandes, sécurité, rendez-vous, documents et famille.",
    how_3_t: "Vous vérifiez et décidez",
    how_3_p: "Vous examinez vos dossiers, décidez quoi faire et poursuivez votre journée tranquillement. Votre boîte d’origine n’est ni modifiée ni supprimée.",
    wait_title: "Commencez avec votre e-mail",
    wait_lede: "L’app est sur app.donexto.com. Nous écrivons depuis support@donexto.com.",
    or_wait: "Ou laissez un message",
    label_name: "Nom",
    label_email: "E-mail",
    label_country: "Pays",
    label_message: "Message",
    ph_name: "Alex",
    ph_email: "vous@email.com",
    ph_message: "Dites-nous comment vous aider",
    opt_us: "États-Unis",
    opt_mx: "Mexique",
    opt_other: "Autre",
    btn_join: "Envoyer",
    btn_sending: "Envoi…",
    form_note: "Le message arrive à support@donexto.com. Nous ne vendons pas de listes.",
    form_ok: "Envoyé. Nous avons reçu votre message.",
    form_err: "Saisissez un e-mail valide.",
    form_msg_err: "Écrivez un message.",
    form_send_err: "Envoi impossible. Écrivez-nous à",
    social_title: "Canal",
    foot_tag: "Do Next To…",
    nav_help: "En quoi il vous aide",
    nav_alerts: "Comment il vous prévient",
    nav_devices: "Appareils",
    cta_how: "Voir comment ça marche",
    board_title: "Vos dossiers du jour",
    board_sub: "Exemple",
    board_1_from: "Banque",
    board_1_txt: "Paiement par carte · 1 280,00 $",
    board_2_from: "Boutique en ligne",
    board_2_txt: "Votre colis est en route · arrive demain",
    board_3_from: "Sécurité",
    board_3_txt: "Nouvelle connexion · il y a 12 min",
    board_4_from: "Santé",
    board_4_txt: "Rendez-vous d’analyses confirmé",
    board_5_from: "École",
    board_5_txt: "Réunion de parents · jeudi 8 h 00",
    help_title: "En quoi Donexto vous aide",
    help_lede: "Donexto transforme les courriers qui comptent vraiment en dossiers clairs et concrets, pour que vous sachiez ce qui s’est passé et quoi faire.",
    help_1_t: "Un prélèvement bancaire",
    help_1_mail: "« Achat par carte de 1 280,00 $ »",
    help_1_p: "Vous voyez le prélèvement comme un dossier, avec la banque et le montant, pour le confirmer ou le vérifier à temps.",
    help_2_t: "Un colis en route",
    help_2_mail: "« Votre commande a été expédiée et arrive demain »",
    help_2_p: "Vous savez ce qui arrive, de quelle boutique et quand, sans chercher parmi des dizaines de courriers.",
    help_3_t: "Un code ou une alerte de sécurité",
    help_3_mail: "« Nouvelle connexion à votre compte »",
    help_3_p: "Les nouvelles connexions, codes et alertes de vos comptes restent visibles pour réagir vite.",
    help_4_t: "Un rendez-vous ou une facture à échéance",
    help_4_mail: "« Votre facture arrive à échéance vendredi »",
    help_4_p: "Les rendez-vous, paiements et documents datés deviennent des dossiers avec leur jour, pour ne pas les oublier.",
    help_5_t: "Un courrier important de votre famille",
    help_5_mail: "« Réunion de parents jeudi à 8 h 00 »",
    help_5_p: "Les messages de votre famille, de l’école ou du travail qui demandent une réponse ne se perdent pas parmi les promotions.",
    help_6_t: "Votre boîte, intacte",
    help_6_p: "Donexto lit seulement votre courrier. Il ne modifie, n’envoie et ne supprime rien dans votre boîte d’origine.",
    alerts_title: "Comment il vous prévient",
    alerts_lede: "Vos dossiers apparaissent organisés dans l’app, et Donexto vous prévient des nouveaux courriers sans vous submerger.",
    alerts_1_t: "Aujourd’hui",
    alerts_1_p: "Le tableau Aujourd’hui réunit les dossiers qui demandent votre attention dans la journée.",
    alerts_2_t: "En attente",
    alerts_2_p: "Les dossiers qui restent ouverts jusqu’à ce que vous les examiniez et décidiez quoi faire.",
    alerts_3_t: "Agenda",
    alerts_3_p: "Rendez-vous, échéances et dates importantes qui arrivent dans votre courrier.",
    alerts_4_t: "Notifications",
    alerts_4_p: "Il vous prévient quand un nouveau courrier important arrive. Pendant le premier téléchargement de votre historique, il ne vous bombarde pas.",
    how_lede: "Trois étapes et c’est fait.",
    devices_title: "Sur quels appareils l’installer",
    devices_lede: "Utilisez Donexto sur votre téléphone ou votre ordinateur avec le même compte.",
    devices_1_t: "Android et Huawei",
    devices_1_p: "Installez l’app officielle Donexto pour Android (APK) depuis cette page.",
    devices_1_btn: "Installer sur Android",
    devices_1_apk: "Télécharger l’APK",
    devices_2_t: "Web, Windows et iPhone",
    devices_2_p: "Accédez tout de suite depuis votre navigateur sur app.donexto.com et ajoutez-la à votre écran d’accueil.",
    devices_2_btn: "Ouvrir app.donexto.com",
    devices_3_t: "Bientôt dans les boutiques",
    devices_3_p: "Donexto sera disponible dans les boutiques officielles :",
  },
  it: {
    nav_how: "Come funziona",
    nav_app: "Apri app",
    lang_label: "Lingua",
    kicker: "I casi reali della tua posta",
    hero_title: "Non perderti più nulla di importante",
    hero_tagline: "Donexto individua i casi reali della tua posta.",
    hero_lede: "Addebiti bancari, ordini, avvisi di sicurezza, appuntamenti, documenti e messaggi importanti della famiglia o del lavoro: Donexto li trova e te li presenta come casi chiari, senza modificare né cancellare nulla della tua casella originale.",
    cta_app: "Entra in Donexto",
    cta_app2: "Prova l’app",
    cta_app3: "Apri l’app",
    cta_install: "📲 Installa l’app",
    cta_android: "🤖 Installa su Android",
    cta_mail: "support@donexto.com",
    trust_1: "Sola lettura: la tua casella originale resta intatta",
    trust_2: "Funziona con Gmail, Yahoo e Outlook",
    trust_3: "Android, Huawei, iPhone, Windows e web",
    video_title: "Donexto in 40 secondi",
    video_lede: "Si dice Do-NEX-to. Scopri il marchio e come funziona.",
    video_caption: "Immagini di marca. Il clip con voce si pubblica quando è pronto.",
    story_play: "Riproduci",
    story_pause: "Pausa",
    story_prev: "Indietro",
    story_next: "Avanti",
    story_vo_toggle: "Copione (voce)",
    story_vo_full:
      "Donexto. Do Next To… Attenzione sulla posta personale. Ciò che chiede azione sale; l’offerta aspetta. Outlook su Microsoft; Gmail su Google; Yahoo e iCloud con password per l’app. Confermi, autorizzi la lettura e vedi cosa fare. app.donexto.com",
    price_title: 'Prezzo chiaro',
    price_lede: 'Prova gratuita di 3 giorni (in arrivo). Poi un piano mensile o annuale.',
    price_plan_t: 'Piano mensile: US$19,99 / €19,99',
    price_plan_p: 'Quanto 4 caffè latte al mese (uno a settimana, circa US$26), scontato a 19,99. Disdici quando vuoi. Alla fine della prova non viene addebitato nulla, a meno che tu non ti abboni.',
    price_annual_t: 'Piano annuale: US$175,99 / €175,99',
    price_annual_p: 'Quanto 3 caffè latte al mese, più 1 mese gratis: circa il 26,7% in meno rispetto a 12 mesi del piano mensile (US$239,88).',
    price_import_t: 'Quanta posta importiamo all’inizio',
    price_import_p: 'Piano mensile: gli ultimi 90 giorni della tua posta. Piano annuale: gli ultimi 6 mesi.',
    price_fx_t: 'Perché vedo un’altra valuta?',
    price_fx_p: 'Mostriamo il prezzo convertito nella valuta del tuo paese, rilevato dalla tua connessione, come riferimento approssimativo. L’addebito reale è in dollari (USD) nelle Americhe e in euro (EUR) nell’Unione europea e nel resto del mondo. La tua banca può applicare il proprio cambio e commissioni. I pagamenti sono gestiti dal nostro processore di pagamento, che calcola anche le imposte.',
    how_title: "Come funziona",
    how_1_t: "Collega la tua posta",
    how_1_p: "Collega il tuo Gmail, Yahoo o Outlook in modo sicuro. Donexto legge soltanto la tua casella originale.",
    how_2_t: "Donexto individua i tuoi casi",
    how_2_p: "Donexto analizza la tua posta e individua i tuoi casi reali: addebiti, ordini, sicurezza, appuntamenti, documenti e famiglia.",
    how_3_t: "Controlli e decidi",
    how_3_p: "Controlli i tuoi casi, decidi cosa fare e prosegui la giornata tranquillo. La tua casella originale non viene modificata né cancellata.",
    wait_title: "Inizia con la tua email",
    wait_lede: "L’app è su app.donexto.com. Scriviamo da support@donexto.com.",
    or_wait: "Oppure lascia un messaggio",
    label_name: "Nome",
    label_email: "Email",
    label_country: "Paese",
    label_message: "Messaggio",
    ph_name: "Alex",
    ph_email: "tu@email.com",
    ph_message: "Dicci come possiamo aiutarti",
    opt_us: "Stati Uniti",
    opt_mx: "Messico",
    opt_other: "Altro",
    btn_join: "Invia",
    btn_sending: "Invio…",
    form_note: "Arriva a support@donexto.com. Non vendiamo liste.",
    form_ok: "Inviato. Abbiamo ricevuto il messaggio.",
    form_err: "Inserisci un’email valida.",
    form_msg_err: "Scrivi un messaggio.",
    form_send_err: "Invio non riuscito. Scrivici a",
    social_title: "Canale",
    foot_tag: "Do Next To…",
    nav_help: "In cosa ti aiuta",
    nav_alerts: "Come ti avvisa",
    nav_devices: "Dispositivi",
    cta_how: "Scopri come funziona",
    board_title: "I tuoi casi di oggi",
    board_sub: "Esempio",
    board_1_from: "Banca",
    board_1_txt: "Addebito con carta · $1.280,00",
    board_2_from: "Negozio online",
    board_2_txt: "Il tuo pacco è in viaggio · arriva domani",
    board_3_from: "Sicurezza",
    board_3_txt: "Nuovo accesso · 12 min fa",
    board_4_from: "Salute",
    board_4_txt: "Appuntamento per le analisi confermato",
    board_5_from: "Scuola",
    board_5_txt: "Riunione dei genitori · giovedì 8:00",
    help_title: "In cosa ti aiuta",
    help_lede: "Donexto trasforma le email che contano davvero in casi chiari e concreti, così sai cosa è successo e cosa fare.",
    help_1_t: "Un addebito della banca",
    help_1_mail: "«Acquisto con la tua carta di $1.280,00»",
    help_1_p: "Vedi l’addebito come un caso, con la banca e l’importo, per confermarlo o controllarlo in tempo.",
    help_2_t: "Un pacco in viaggio",
    help_2_mail: "«Il tuo ordine è stato spedito e arriva domani»",
    help_2_p: "Sai cosa sta arrivando, da quale negozio e quando, senza cercare tra decine di email.",
    help_3_t: "Un codice o un avviso di sicurezza",
    help_3_mail: "«Nuovo accesso al tuo account»",
    help_3_p: "Nuovi accessi, codici e avvisi dei tuoi account restano in vista, così puoi reagire subito.",
    help_4_t: "Un appuntamento o una bolletta in scadenza",
    help_4_mail: "«La tua bolletta scade venerdì»",
    help_4_p: "Appuntamenti, pagamenti e documenti con una data diventano casi con il loro giorno, così non ti sfuggono.",
    help_5_t: "Un’email importante della tua famiglia",
    help_5_mail: "«Riunione dei genitori giovedì alle 8:00»",
    help_5_p: "I messaggi della famiglia, della scuola o del lavoro che richiedono una risposta non si perdono tra le promozioni.",
    help_6_t: "La tua casella, intatta",
    help_6_p: "Donexto legge soltanto la tua posta. Non modifica, non invia e non cancella nulla della tua casella originale.",
    alerts_title: "Come ti avvisa",
    alerts_lede: "I tuoi casi appaiono ordinati nell’app e Donexto ti avvisa delle nuove email senza sommergerti di avvisi.",
    alerts_1_t: "Oggi",
    alerts_1_p: "La bacheca Oggi raccoglie i casi che richiedono la tua attenzione nella giornata.",
    alerts_2_t: "In sospeso",
    alerts_2_p: "I casi che restano aperti finché non li controlli e decidi cosa fare.",
    alerts_3_t: "Agenda",
    alerts_3_p: "Appuntamenti, scadenze e date importanti che arrivano nella tua posta.",
    alerts_4_t: "Notifiche",
    alerts_4_p: "Ti avvisa quando arriva una nuova email importante. Durante il primo download della tua cronologia non ti sommerge di avvisi.",
    how_lede: "Tre passaggi e hai finito.",
    devices_title: "Su quali dispositivi si installa",
    devices_lede: "Usa Donexto sul telefono o sul computer con lo stesso account.",
    devices_1_t: "Android e Huawei",
    devices_1_p: "Installa l’app ufficiale Donexto per Android (APK) da questa pagina.",
    devices_1_btn: "Installa su Android",
    devices_1_apk: "Scarica l’APK",
    devices_2_t: "Web, Windows e iPhone",
    devices_2_p: "Entra subito dal browser su app.donexto.com e aggiungila alla schermata Home.",
    devices_2_btn: "Apri app.donexto.com",
    devices_3_t: "Presto negli store",
    devices_3_p: "Donexto sarà disponibile negli store ufficiali:",
  },
  pt: {
    nav_how: "Como funciona",
    nav_app: "Abrir app",
    lang_label: "Idioma",
    kicker: "Casos reais do seu e-mail",
    hero_title: "Não deixe escapar nada importante",
    hero_tagline: "O Donexto detecta os casos reais do seu e-mail.",
    hero_lede: "Cobranças bancárias, encomendas, alertas de segurança, consultas, documentos e mensagens importantes da família ou do trabalho: o Donexto os encontra e apresenta como casos claros, sem modificar nem apagar nada da sua caixa original.",
    cta_app: "Entrar no Donexto",
    cta_app2: "Provar a app",
    cta_app3: "Abrir a app",
    cta_install: "📲 Instalar o app",
    cta_android: "🤖 Instalar no Android",
    cta_mail: "support@donexto.com",
    trust_1: "Somente leitura: sua caixa original fica intacta",
    trust_2: "Funciona com Gmail, Yahoo e Outlook",
    trust_3: "Android, Huawei, iPhone, Windows e web",
    video_title: "Donexto em 40 segundos",
    video_lede: "Diz-se Do-NEX-to. Conheça a marca e como funciona.",
    video_caption: "Imagens de marca. O clipe com voz publica-se quando estiver pronto.",
    story_play: "Reproduzir",
    story_pause: "Pausar",
    story_prev: "Anterior",
    story_next: "Seguinte",
    story_vo_toggle: "Guião (voz off)",
    story_vo_full:
      "Donexto. Do Next To… Atenção sobre o correio pessoal. O que pede ação sobe; a oferta espera. Outlook na Microsoft; Gmail no Google; Yahoo e iCloud com palavra-passe de app. Confirma, autoriza a leitura e vê o que segue. app.donexto.com",
    price_title: 'Preço claro',
    price_lede: 'Teste grátis de 3 dias (em breve). Depois, um plano mensal ou anual.',
    price_plan_t: 'Plano mensal: US$19,99 / €19,99',
    price_plan_p: 'O que custam 4 cafés com leite por mês (um por semana, cerca de US$26), com desconto para 19,99. Cancele quando quiser. Ao terminar o teste nada é cobrado, a menos que você assine.',
    price_annual_t: 'Plano anual: US$175,99 / €175,99',
    price_annual_p: 'O que custam 3 cafés com leite por mês, mais 1 mês grátis: cerca de 26,7% menos que 12 meses do plano mensal (US$239,88).',
    price_import_t: 'Quanto correio trazemos no início',
    price_import_p: 'Plano mensal: os últimos 90 dias do seu correio. Plano anual: os últimos 6 meses.',
    price_fx_t: 'Por que vejo outra moeda?',
    price_fx_p: 'Mostramos o preço convertido para a moeda do seu país, detectado pela sua conexão, como referência aproximada. A cobrança real é em dólares (USD) nas Américas e em euros (EUR) na União Europeia e no resto do mundo. Seu banco pode aplicar a própria taxa de câmbio e tarifas. Os pagamentos são feitos pelo nosso processador de pagamentos, que também calcula os impostos.',
    how_title: "Como funciona",
    how_1_t: "Conecte seu e-mail",
    how_1_p: "Conecte seu Gmail, Yahoo ou Outlook com segurança. O Donexto apenas lê sua caixa original.",
    how_2_t: "O Donexto detecta seus casos",
    how_2_p: "O Donexto analisa seu e-mail e detecta seus casos reais: cobranças, encomendas, segurança, consultas, documentos e família.",
    how_3_t: "Você revisa e decide",
    how_3_p: "Você revisa seus casos, decide o que fazer e segue seu dia tranquilo. Sua caixa original não é modificada nem apagada.",
    wait_title: "Comece com o seu correio",
    wait_lede: "A app está em app.donexto.com. Escrevemos de support@donexto.com.",
    or_wait: "Ou deixe uma mensagem",
    label_name: "Nome",
    label_email: "Correio",
    label_country: "País",
    label_message: "Mensagem",
    ph_name: "Alex",
    ph_email: "voce@email.com",
    ph_message: "Conte-nos como podemos ajudar",
    opt_us: "Estados Unidos",
    opt_mx: "México",
    opt_other: "Outro",
    btn_join: "Enviar",
    btn_sending: "A enviar…",
    form_note: "Chega a support@donexto.com. Não vendemos listas.",
    form_ok: "Enviado. Recebemos a sua mensagem.",
    form_err: "Escreva um correio válido.",
    form_msg_err: "Escreva uma mensagem.",
    form_send_err: "Não foi possível enviar. Escreva para",
    social_title: "Canal",
    foot_tag: "Do Next To…",
    nav_help: "Em que ajuda",
    nav_alerts: "Como avisa",
    nav_devices: "Dispositivos",
    cta_how: "Ver como funciona",
    board_title: "Seus casos de hoje",
    board_sub: "Exemplo",
    board_1_from: "Banco",
    board_1_txt: "Cobrança no cartão · $1.280,00",
    board_2_from: "Loja online",
    board_2_txt: "Sua encomenda está a caminho · chega amanhã",
    board_3_from: "Segurança",
    board_3_txt: "Novo início de sessão · há 12 min",
    board_4_from: "Saúde",
    board_4_txt: "Consulta de exames confirmada",
    board_5_from: "Escola",
    board_5_txt: "Reunião de pais · quinta 8:00",
    help_title: "Em que o Donexto ajuda",
    help_lede: "O Donexto transforma os e-mails que realmente importam em casos claros e práticos, para você saber o que aconteceu e o que fazer.",
    help_1_t: "Uma cobrança do banco",
    help_1_mail: "«Compra com seu cartão de $1.280,00»",
    help_1_p: "Você vê a cobrança como um caso, com o banco e o valor, para confirmá-la ou revisá-la a tempo.",
    help_2_t: "Uma encomenda a caminho",
    help_2_mail: "«Seu pedido foi enviado e chega amanhã»",
    help_2_p: "Você sabe o que vem, de qual loja e quando chega, sem procurar entre dezenas de e-mails.",
    help_3_t: "Um código ou alerta de segurança",
    help_3_mail: "«Novo início de sessão na sua conta»",
    help_3_p: "Novos acessos, códigos e alertas das suas contas ficam à vista para você reagir rápido.",
    help_4_t: "Uma consulta ou fatura a vencer",
    help_4_mail: "«Sua fatura vence na sexta»",
    help_4_p: "Consultas, pagamentos e documentos com data viram casos com o seu dia, para não passarem despercebidos.",
    help_5_t: "Um e-mail importante da sua família",
    help_5_mail: "«Reunião de pais na quinta às 8:00»",
    help_5_p: "As mensagens da família, da escola ou do trabalho que pedem resposta não se perdem entre promoções.",
    help_6_t: "Sua caixa, intacta",
    help_6_p: "O Donexto apenas lê seu e-mail. Não modifica, não envia e não apaga nada da sua caixa original.",
    alerts_title: "Como o Donexto avisa",
    alerts_lede: "Seus casos aparecem organizados no app, e o Donexto avisa sobre e-mails novos sem encher você de avisos.",
    alerts_1_t: "Hoje",
    alerts_1_p: "O painel Hoje reúne os casos que pedem sua atenção no dia.",
    alerts_2_t: "Pendentes",
    alerts_2_p: "Os casos que continuam abertos até você revisá-los e decidir o que fazer.",
    alerts_3_t: "Agenda",
    alerts_3_p: "Consultas, vencimentos e datas importantes que chegam no seu e-mail.",
    alerts_4_t: "Notificações",
    alerts_4_p: "Avisa quando chega um e-mail novo importante. Durante o primeiro download do seu histórico, não bombardeia você.",
    how_lede: "Três passos e pronto.",
    devices_title: "Em quais dispositivos se instala",
    devices_lede: "Use o Donexto no celular ou no computador com a mesma conta.",
    devices_1_t: "Android e Huawei",
    devices_1_p: "Instale o app oficial do Donexto para Android (APK) a partir desta página.",
    devices_1_btn: "Instalar no Android",
    devices_1_apk: "Baixar APK",
    devices_2_t: "Web, Windows e iPhone",
    devices_2_p: "Entre imediatamente pelo navegador em app.donexto.com e adicione à tela inicial.",
    devices_2_btn: "Abrir app.donexto.com",
    devices_3_t: "Em breve nas lojas",
    devices_3_p: "O Donexto estará disponível nas lojas oficiais:",
  },
};

const storyShots = {
  es: [
    {
      id: "marca",
      duration: 6,
      label: "01 · 0:00–0:06",
      chapter: "Marca",
      line: "Donexto. Do Next To… Atención sobre tu correo personal.",
      html: `<img class="vis-photo" src="./brand-youtube.webp" alt="" />`,
    },
    {
      id: "para-quien",
      duration: 8,
      label: "02 · 0:06–0:14",
      chapter: "Casos",
      line: "Lo que pide acción. El resto espera.",
      html: `<img class="vis-photo wide" src="./brand-escritorio.webp" alt="" />`,
    },
    {
      id: "google",
      duration: 8,
      label: "03 · 0:14–0:22",
      chapter: "Acceso",
      line: "Outlook en Microsoft. Gmail en Google. Yahoo e iCloud con clave de app.",
      html: `
        <div class="vis-steps">
          <div class="vis-step"><span>1</span><strong>Outlook</strong><p style="margin:.35rem 0 0;color:var(--muted);font-size:.85rem">Microsoft</p></div>
          <div class="vis-step"><span>2</span><strong>Gmail</strong><p style="margin:.35rem 0 0;color:var(--muted);font-size:.85rem">Google</p></div>
          <div class="vis-step"><span>3</span><strong>Yahoo / iCloud</strong><p style="margin:.35rem 0 0;color:var(--muted);font-size:.85rem">clave de app</p></div>
        </div>`,
    },
    {
      id: "mismo-gmail",
      duration: 6,
      label: "04 · 0:22–0:28",
      chapter: "Cuenta",
      line: "El mismo correo es cuenta Donexto y buzón vigilado.",
      html: `
        <div class="vis-phone">
          <span class="vis-chip">tú@correo.com</span>
          <div class="vis-row good"><strong>Cuenta Donexto</strong><span class="tag">mismo</span></div>
          <div class="vis-row good"><strong>Buzón</strong><span class="tag">mismo</span></div>
        </div>`,
    },
    {
      id: "verificar",
      duration: 7,
      label: "05 · 0:28–0:35",
      chapter: "Lectura",
      line: "Confirmas el mail y autorizas la lectura. El buzón no se reescribe.",
      html: `
        <div class="vis-stack">
          <div class="vis-row"><strong>Correo de Donexto</strong><em>confirmar</em></div>
          <div class="vis-row good"><strong>Autorizas lectura</strong><span class="tag">OK</span></div>
        </div>`,
    },
    {
      id: "priorizar",
      duration: 5,
      label: "06 · 0:35–0:40",
      chapter: "Tus casos",
      line: "Donexto te muestra tus casos. app.donexto.com",
      html: `
        <div class="vis-cta">
          <img class="vis-photo" src="./brand-youtube.webp" alt="" />
          <strong>app.donexto.com</strong>
          <span>Donexto · Do Next To…</span>
        </div>`,
    },
  ],
  en: [
    {
      id: "marca",
      duration: 6,
      label: "01 · 0:00–0:06",
      chapter: "Brand",
      line: "Donexto. Do Next To… Attention on personal email.",
      html: `<img class="vis-photo" src="./brand-youtube.webp" alt="" />`,
    },
    {
      id: "para-quien",
      duration: 8,
      label: "02 · 0:06–0:14",
      chapter: "Cases",
      line: "What needs action. Everything else waits.",
      html: `<img class="vis-photo wide" src="./brand-escritorio.webp" alt="" />`,
    },
    {
      id: "google",
      duration: 8,
      label: "03 · 0:14–0:22",
      chapter: "Access",
      line: "Outlook on Microsoft. Gmail on Google. Yahoo and iCloud with an app password.",
      html: `
        <div class="vis-steps">
          <div class="vis-step"><span>1</span><strong>Outlook</strong><p style="margin:.35rem 0 0;color:var(--muted);font-size:.85rem">Microsoft</p></div>
          <div class="vis-step"><span>2</span><strong>Gmail</strong><p style="margin:.35rem 0 0;color:var(--muted);font-size:.85rem">Google</p></div>
          <div class="vis-step"><span>3</span><strong>Yahoo / iCloud</strong><p style="margin:.35rem 0 0;color:var(--muted);font-size:.85rem">app password</p></div>
        </div>`,
    },
    {
      id: "mismo-gmail",
      duration: 6,
      label: "04 · 0:22–0:28",
      chapter: "Account",
      line: "The same address is Donexto account and watched mailbox.",
      html: `
        <div class="vis-phone">
          <span class="vis-chip">you@email.com</span>
          <div class="vis-row good"><strong>Donexto account</strong><span class="tag">same</span></div>
          <div class="vis-row good"><strong>Mailbox</strong><span class="tag">same</span></div>
        </div>`,
    },
    {
      id: "verificar",
      duration: 7,
      label: "05 · 0:28–0:35",
      chapter: "Reading",
      line: "You confirm the email and authorize reading. The mailbox is not rewritten.",
      html: `
        <div class="vis-stack">
          <div class="vis-row"><strong>Email from Donexto</strong><em>confirm</em></div>
          <div class="vis-row good"><strong>Authorize reading</strong><span class="tag">OK</span></div>
        </div>`,
    },
    {
      id: "priorizar",
      duration: 5,
      label: "06 · 0:35–0:40",
      chapter: "Your cases",
      line: "Donexto shows you your cases. app.donexto.com",
      html: `
        <div class="vis-cta">
          <img class="vis-photo" src="./brand-youtube.webp" alt="" />
          <strong>app.donexto.com</strong>
          <span>Donexto · Do Next To…</span>
        </div>`,
    },
  ],
};

const LANGUAGE_STORAGE_KEY = "donexto-language";
const APP_LANGUAGES = ["es", "en", "fr", "it", "pt"];

function isAppLanguage(value) {
  return APP_LANGUAGES.includes(value);
}

function readStoredLanguage() {
  try {
    const stored = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
    return isAppLanguage(stored) ? stored : null;
  } catch {
    return null;
  }
}

function writeStoredLanguage(next) {
  try {
    window.localStorage.setItem(LANGUAGE_STORAGE_KEY, next);
  } catch {
    /* ignore */
  }
}

function languageFromBrowser() {
  const value = (navigator.language || "").toLowerCase();
  if (value.startsWith("es")) return "es";
  if (value.startsWith("en")) return "en";
  if (value.startsWith("fr")) return "fr";
  if (value.startsWith("it")) return "it";
  if (value.startsWith("pt")) return "pt";
  return "es";
}

let lang = readStoredLanguage() || languageFromBrowser();
let shotIndex = 0;
let playing = false;
let rafId = 0;
let shotStartedAt = 0;
let elapsedInShot = 0;

function shots() {
  return storyShots[lang] || storyShots.en;
}

function totalDuration() {
  return shots().reduce((s, x) => s + x.duration, 0);
}

function formatTime(sec) {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, "0")}`;
}

function timeBeforeShot(i) {
  return shots()
    .slice(0, i)
    .reduce((s, x) => s + x.duration, 0);
}

function renderShot(i, preserveProgress) {
  const list = shots();
  const shot = list[Math.max(0, Math.min(i, list.length - 1))];
  shotIndex = list.indexOf(shot);

  const visual = document.getElementById("storyVisual");
  const line = document.getElementById("storyLine");
  const label = document.getElementById("storyShotLabel");
  if (visual) visual.innerHTML = shot.html;
  if (line) line.textContent = shot.line;
  if (label) label.textContent = shot.label;

  document.querySelectorAll("#storyChapters button").forEach((btn, idx) => {
    btn.setAttribute("aria-current", idx === shotIndex ? "true" : "false");
  });

  if (!preserveProgress) {
    elapsedInShot = 0;
    shotStartedAt = performance.now();
  }
  updateProgress();
}

function updateProgress() {
  const list = shots();
  const shot = list[shotIndex];
  const total = totalDuration();
  const abs = timeBeforeShot(shotIndex) + Math.min(elapsedInShot, shot.duration);
  const pct = (abs / total) * 100;
  const bar = document.getElementById("storyProgress");
  const time = document.getElementById("storyTime");
  if (bar) bar.style.width = `${pct}%`;
  if (time) time.textContent = `${formatTime(abs)} / ${formatTime(total)}`;
}

function tick(now) {
  if (!playing) return;
  const list = shots();
  const shot = list[shotIndex];
  elapsedInShot = (now - shotStartedAt) / 1000;
  updateProgress();

  if (elapsedInShot >= shot.duration) {
    if (shotIndex < list.length - 1) {
      shotIndex += 1;
      renderShot(shotIndex, false);
    } else {
      playing = false;
      syncPlayButton();
      elapsedInShot = shot.duration;
      updateProgress();
      return;
    }
  }
  rafId = requestAnimationFrame(tick);
}

function setPlaying(next) {
  playing = next;
  syncPlayButton();
  if (playing) {
    shotStartedAt = performance.now() - elapsedInShot * 1000;
    cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(tick);
  } else {
    cancelAnimationFrame(rafId);
  }
}

function syncPlayButton() {
  const btn = document.getElementById("storyPlay");
  const dict = strings[lang] || strings.es;
  if (!btn) return;
  btn.textContent = playing ? dict.story_pause : dict.story_play;
}

function buildChapters() {
  const ol = document.getElementById("storyChapters");
  if (!ol) return;
  ol.innerHTML = "";
  shots().forEach((shot, idx) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = shot.chapter;
    btn.addEventListener("click", () => {
      shotIndex = idx;
      renderShot(shotIndex, false);
      if (playing) {
        shotStartedAt = performance.now();
      }
    });
    li.appendChild(btn);
    ol.appendChild(li);
  });
}

function applyLang() {
  const wasPlaying = playing;
  if (wasPlaying) setPlaying(false);

  writeStoredLanguage(lang);
  const dict = strings[lang] || strings.es;
  document.documentElement.lang = lang;

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (!key || dict[key] == null) return;
    el.textContent = dict[key];
    // Precios sin cortar en pantallas angostas (US$175.99, €19.99).
    if (/(?:US\$|MX\$|R\$|€)\s?\d|\d\s?(?:US\$|€)/.test(el.textContent)) {
      el.innerHTML = el.innerHTML.replace(/(?:US\$|MX\$|R\$|€)\s?\d[\d.,]*|\d[\d.,]*\d\s?(?:US\$|€)/g, (m) => `<bdi class="price-nowrap">${m}</bdi>`);
    }
  });

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key && dict[key] != null) el.setAttribute("placeholder", dict[key]);
  });

  const langSelect = document.getElementById("langSelect");
  if (langSelect && langSelect.value !== lang) {
    langSelect.value = lang;
  }

  document.querySelectorAll('a[href^="mailto"]').forEach((mailBtn) => {
    const isCta =
      mailBtn.classList.contains("ghost") ||
      mailBtn.getAttribute("data-i18n") === "cta_mail";
    if (isCta) {
      mailBtn.setAttribute(
        "href",
        lang === "es"
          ? "mailto:support@donexto.com?subject=Donexto%20contacto"
          : "mailto:support@donexto.com?subject=Donexto%20contact",
      );
    }
  });

  buildChapters();
  shotIndex = Math.min(shotIndex, shots().length - 1);
  renderShot(shotIndex, false);
  syncPlayButton();
}

document.getElementById("langSelect")?.addEventListener("change", (event) => {
  const next = event.target?.value;
  if (!isAppLanguage(next) || next === lang) {
    return;
  }
  lang = next;
  writeStoredLanguage(next);
  applyLang();
});

document.getElementById("year").textContent = String(new Date().getFullYear());

document.getElementById("storyPlay")?.addEventListener("click", () => {
  if (!playing && shotIndex === shots().length - 1 && elapsedInShot >= shots()[shotIndex].duration - 0.05) {
    shotIndex = 0;
    renderShot(0, false);
  }
  setPlaying(!playing);
});

document.getElementById("storyPrev")?.addEventListener("click", () => {
  shotIndex = Math.max(0, shotIndex - 1);
  renderShot(shotIndex, false);
  if (playing) shotStartedAt = performance.now();
});

document.getElementById("storyNext")?.addEventListener("click", () => {
  shotIndex = Math.min(shots().length - 1, shotIndex + 1);
  renderShot(shotIndex, false);
  if (playing) shotStartedAt = performance.now();
});

const CONTACT_API =
  "/api/hms/public/contact";

function paintFormStatus(status, tone) {
  status.hidden = false;
  if (tone === "ok") {
    status.style.background = "rgba(36, 200, 202, 0.2)";
    status.style.color = "#9fe8e4";
    return;
  }
  status.style.background = "rgba(140, 40, 28, 0.28)";
  status.style.color = "#ffb4a8";
}

function paintSendFailure(status, dict) {
  paintFormStatus(status, "err");
  status.replaceChildren();
  status.append(document.createTextNode(`${dict.form_send_err} `));
  const link = document.createElement("a");
  link.href = "mailto:support@donexto.com";
  link.textContent = "support@donexto.com";
  status.append(link);
}

document.getElementById("waitForm")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = document.getElementById("formStatus");
  const button = form.querySelector('button[type="submit"]');
  const dict = strings[lang] || strings.es;
  const data = new FormData(form);
  const name = String(data.get("name") || "").trim();
  const email = String(data.get("email") || "").trim().toLowerCase();
  const country = String(data.get("country") || "MX");
  const message = String(data.get("message") || "").trim();
  const website = String(data.get("website") || "");
  const turnstileToken = String(data.get("cf-turnstile-response") || "");

  if (!email.includes("@") || email.length < 5) {
    paintFormStatus(status, "err");
    status.replaceChildren(document.createTextNode(dict.form_err));
    return;
  }
  if (!message) {
    paintFormStatus(status, "err");
    status.replaceChildren(document.createTextNode(dict.form_msg_err));
    return;
  }

  if (button) {
    button.disabled = true;
    button.textContent = dict.btn_sending || dict.btn_join;
  }

  try {
    const response = await fetch(CONTACT_API, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        name,
        email,
        country,
        message,
        lang,
        website,
        turnstile_token: turnstileToken,
      }),
      signal: AbortSignal.timeout(15000),
    });
    if (window.turnstile) window.turnstile.reset();
    if (!response.ok) {
      paintSendFailure(status, dict);
      return;
    }
    paintFormStatus(status, "ok");
    status.replaceChildren(document.createTextNode(dict.form_ok));
    form.reset();
  } catch {
    paintSendFailure(status, dict);
  } finally {
    if (button) {
      const current = strings[lang] || strings.es;
      button.disabled = false;
      button.textContent = current.btn_join;
    }
  }
});

applyLang();

// Android (incluye Huawei): un solo flujo de instalación, directo al APK nativo.
(function () {
  var ua = navigator.userAgent || "";
  var isAndroid = /Android/i.test(ua) || /HarmonyOS/i.test(ua);
  if (!isAndroid) return;
  document.querySelectorAll('a.install[href*="instalar=1"]').forEach(function (a) {
    a.setAttribute("href", "./instalar-android.html");
    a.setAttribute("data-android-apk", "1");
  });
  document.querySelectorAll("[data-android-only-hide]").forEach(function (el) {
    el.hidden = true;
    el.style.display = "none";
  });
})();
