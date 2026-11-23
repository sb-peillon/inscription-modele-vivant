import os
import smtplib
import ssl
import logging
import mimetypes
import queue
import threading
import inspect
import sys
import importlib
import asyncio
import re
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import List, Union, Optional, Callable, Any, Dict

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)


def get_smtp_config(config: Optional[dict] = None) -> dict:
    """
    Récupère la configuration SMTP à partir d'un dictionnaire optionnel
    ou des variables d'environnement lues via os.getenv().
    
    Variables d'environnement supportées :
      - SMTP_SERVER / SMTP_HOST : Hôte du serveur SMTP (ex: smtp-relay.brevo.com)
      - SMTP_PORT : Port SMTP (ex: 587, 465, 2525)
      - SMTP_USER / SMTP_USERNAME / SMTP_LOGIN : Identifiant / clé API SMTP
      - SMTP_PASSWORD / SMTP_PASS / SMTP_KEY : Mot de passe / clé secrète SMTP
      - SMTP_FROM / SMTP_FROM_EMAIL / SENDER_EMAIL : Adresse e-mail expéditeur
      - SMTP_FROM_NAME / SENDER_NAME : Nom affiché de l'expéditeur
      - SMTP_USE_SSL : True pour SSL direct (port 465)
      - SMTP_USE_TLS : True pour STARTTLS (port 587)
      - SMTP_TIMEOUT : Délai d'attente réseau en secondes (défaut : 30)
      - SMTP_UNSUBSCRIBE : Lien de désinscription inséré dans {{unsubscribe}} (défaut : mailto:<SMTP_FROM>)
    """
    cfg = config or {}

    server = (
        cfg.get("server")
        or cfg.get("host")
        or os.getenv("SMTP_SERVER")
        or os.getenv("SMTP_HOST")
    )

    port_raw = (
        cfg.get("port")
        or os.getenv("SMTP_PORT")
        or "587"
    )
    try:
        port = int(port_raw)
    except (ValueError, TypeError):
        port = 587

    user = (
        cfg.get("user")
        or cfg.get("username")
        or os.getenv("SMTP_USER")
        or os.getenv("SMTP_USERNAME")
        or os.getenv("SMTP_LOGIN")
    )

    password = (
        cfg.get("password")
        or cfg.get("pass")
        or os.getenv("SMTP_PASSWORD")
        or os.getenv("SMTP_PASS")
        or os.getenv("SMTP_KEY")
    )

    from_email = (
        cfg.get("from_email")
        or cfg.get("from")
        or cfg.get("sender_email")
        or os.getenv("SMTP_FROM")
        or os.getenv("SMTP_FROM_EMAIL")
        or os.getenv("SENDER_EMAIL")
        or os.getenv("EMAIL_FROM")
        or user
    )

    from_name = (
        cfg.get("from_name")
        or cfg.get("sender_name")
        or os.getenv("SMTP_FROM_NAME")
        or os.getenv("SENDER_NAME")
    )

    # Détection SSL direct (port 465 usuel)
    use_ssl_val = cfg.get("use_ssl")
    if use_ssl_val is None:
        env_ssl = os.getenv("SMTP_USE_SSL")
        if env_ssl is not None:
            use_ssl = env_ssl.strip().lower() in ("true", "1", "yes")
        else:
            use_ssl = (port == 465)
    else:
        use_ssl = bool(use_ssl_val)

    # Détection STARTTLS (port 587 usuel)
    use_tls_val = cfg.get("use_tls")
    if use_tls_val is None:
        env_tls = os.getenv("SMTP_USE_TLS")
        if env_tls is not None:
            use_tls = env_tls.strip().lower() in ("true", "1", "yes")
        else:
            use_tls = not use_ssl
    else:
        use_tls = bool(use_tls_val)

    timeout_raw = cfg.get("timeout") or os.getenv("SMTP_TIMEOUT") or "30"
    try:
        timeout = float(timeout_raw)
    except (ValueError, TypeError):
        timeout = 30.0

    unsubscribe = (
        cfg.get("unsubscribe")
        or os.getenv("SMTP_UNSUBSCRIBE")
        or (f"mailto:{from_email}" if from_email else "")
    )

    return {
        "server": server,
        "port": port,
        "user": user,
        "password": password,
        "from_email": from_email,
        "from_name": from_name,
        "use_ssl": use_ssl,
        "use_tls": use_tls,
        "timeout": timeout,
        "unsubscribe": unsubscribe,
    }


def send_mail(
    to_emails: Union[str, List[str]],
    subject: str,
    text_content: str,
    html_content: Optional[str] = None,
    attachments: Optional[List[str]] = None,
    config: Optional[dict] = None,
    raise_exceptions: bool = True
) -> bool:
    """
    Fonction universelle pour envoyer un e-mail via SMTP.
    Fonctionne avec Brevo, Mailjet, Resend, AWS SES, etc
    SMTP ne permet de savoir la statut d'envoi du mail de manière fiable => bool

    La configuration du serveur est lue par défaut dans les variables
    d'environnement via os.getenv() (ou surchargée via le paramètre config).

    :param to_emails: Adresse ou liste d'adresses e-mail des destinataires.
    :param subject: Sujet de l'e-mail.
    :param text_content: Contenu en texte brut (fallback obligatoire).
    :param html_content: Contenu au format HTML (optionnel).
    :param attachments: Liste de chemins de fichiers à joindre (optionnel).
    :param config: Dictionnaire de configuration SMTP optionnel pour surcharger l'environnement.
    :param raise_exceptions: Si True, lève une exception en cas d'erreur. Si False, loggue et renvoie False.
    :return: True si l'e-mail a été envoyé avec succès, False sinon.
    """
    try:
        smtp_cfg = get_smtp_config(config)

        server_host = smtp_cfg["server"]
        if not server_host:
            raise ValueError(
                "Le serveur SMTP n'est pas configuré. "
                "Veuillez définir la variable d'environnement SMTP_SERVER ou SMTP_HOST."
            )

        from_email = smtp_cfg["from_email"]
        if not from_email:
            raise ValueError(
                "L'adresse expéditeur n'est pas configurée. "
                "Veuillez définir la variable d'environnement SMTP_FROM ou SMTP_USER."
            )

        # Normalisation des destinataires
        if isinstance(to_emails, str):
            recipients = [addr.strip() for addr in to_emails.split(",") if addr.strip()]
        elif isinstance(to_emails, (list, tuple, set)):
            recipients = [str(addr).strip() for addr in to_emails if str(addr).strip()]
        else:
            recipients = [str(to_emails).strip()]

        if not recipients:
            raise ValueError("Aucun destinataire valide spécifié.")

        # Construction du message MIME moderne avec EmailMessage
        msg = EmailMessage()
        msg["Subject"] = subject
        if smtp_cfg["from_name"]:
            msg["From"] = formataddr((smtp_cfg["from_name"], from_email)) # formatage RFC
        else:
            msg["From"] = from_email

        msg["To"] = ", ".join(recipients)

        # Contenu texte brut obligatoire
        if text_content and "{{" in text_content:
            unsubscribe_link = (
                smtp_cfg.get("unsubscribe")
                or os.getenv("SMTP_UNSUBSCRIBE")
                or f"mailto:{from_email}"
            )
            text_content = re.sub(r"\{\{unsubscribe\}\}", unsubscribe_link, text_content)

        msg.set_content(text_content or "")

        # Version HTML alternative si fournie
        if html_content:
            unsubscribe_link = (
                smtp_cfg.get("unsubscribe")
                or os.getenv("SMTP_UNSUBSCRIBE")
                or f"mailto:{from_email}"
            )
            html_content = re.sub(r"\{\{unsubscribe\}\}", unsubscribe_link, html_content)
            msg.add_alternative(html_content, subtype="html")

        # Pièces jointes éventuelles
        if attachments:
            for attach_path in attachments:
                path = Path(attach_path)
                if not path.is_file():
                    logger.warning("Pièce jointe introuvable : %s", attach_path)
                    continue

                ctype, encoding = mimetypes.guess_type(str(path))
                if ctype is None or encoding is not None:
                    ctype = "application/octet-stream"
                maintype, subtype = ctype.split("/", 1)

                with open(path, "rb") as f:
                    file_data = f.read()

                msg.add_attachment(
                    file_data,
                    maintype=maintype,
                    subtype=subtype,
                    filename=path.name,
                )

        port = smtp_cfg["port"]
        timeout = smtp_cfg["timeout"]
        username = smtp_cfg["user"]
        password = smtp_cfg["password"]
        use_ssl = smtp_cfg["use_ssl"]
        use_tls = smtp_cfg["use_tls"]

        # Connexion SMTP
        server = None
        try:
            if use_ssl:
                ssl_context = ssl.create_default_context()
                server = smtplib.SMTP_SSL(server_host, port, timeout=timeout, context=ssl_context)
            else:
                server = smtplib.SMTP(server_host, port, timeout=timeout)
                server.ehlo()
                if use_tls:
                    ssl_context = ssl.create_default_context()
                    server.starttls(context=ssl_context)
                    server.ehlo()

            # Authentification si identifiants fournis
            if username and password:
                server.login(username, password)

            # Envoi du message
            server.send_message(msg, from_addr=from_email, to_addrs=recipients)
            logger.info("E-mail envoyé avec succès à %s (sujet: '%s')", recipients, subject)
            return True

        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    pass

    except Exception as exc:
        logger.error("Erreur lors de l'envoi de l'e-mail à %s : %s", to_emails, exc, exc_info=True)
        if raise_exceptions:
            raise
        return False


def send_test_mail(
    recipient: str,
    attachments: Optional[List[str]] = None,
    config: Optional[dict] = None
) -> bool:
    """
    Fonction de test envoyant un e-mail complet (texte brut + version HTML)
    au destinataire spécifié afin de valider la configuration SMTP.

    :param recipient: Adresse e-mail du destinataire pour le test.
    :param attachments: Liste de pièces jointes optionnelles pour tester les fichiers joints.
    :param config: Configuration SMTP optionnelle.
    :return: True si l'envoi a réussi, False sinon.
    """
    subject = "Test de notification SMTP - Atelier Modèle Vivant"

    text_content = (
        "Bonjour,\n\n"
        "Ceci est un e-mail de test envoyé via le module mail_notification.\n"
        "Si vous recevez ce message, votre configuration SMTP fonctionne correctement !\n\n"
        "Cordialement,\n"
        "L'équipe Atelier Modèle Vivant\n"
        "\n"
        "    Cet e-mail a été envoyé par l'Atelier Blanc.\n"
        "    Cliquer ici pour ne plus recevoir nos e-mails: {{unsubscribe}}\n"
    )

    html_content = (
        "<!DOCTYPE html>\n"
        "<html lang='fr'>\n"
        "<head>\n"
        "  <meta charset='utf-8'>\n"
        "  <title>Test SMTP</title>\n"
        "</head>\n"
        "<body style='font-family: Arial, sans-serif; color: #333; line-height: 1.6; margin: 0; padding: 20px;'>\n"
        "  <div style='max-width: 600px; margin: 0 auto; background: #ffffff; border: 1px solid #e0e0e0; "
        "border-radius: 8px; overflow: hidden; box-shadow: 0 2px 4px rgba(0,0,0,0.05);'>\n"
        "    <div style='background-color: #2c3e50; color: #ffffff; padding: 18px 24px;'>\n"
        "      <h2 style='margin: 0; font-size: 20px;'>Atelier Modèle Vivant</h2>\n"
        "    </div>\n"
        "    <div style='padding: 24px;'>\n"
        "      <h3 style='color: #2c3e50; margin-top: 0;'>Test de notification SMTP</h3>\n"
        "      <p>Bonjour,</p>\n"
        "      <p>Ceci est un e-mail de test complet envoyé depuis le module <code>mail_notification</code>.</p>\n"
        "      <div style='background-color: #e8f5e9; border-left: 4px solid #4caf50; padding: 12px 16px; margin: 20px 0;'>\n"
        "        <p style='margin: 0; color: #2e7d32; font-weight: bold;'>Succès de connexion SMTP !</p>\n"
        "        <p style='margin: 4px 0 0 0; color: #388e3c; font-size: 14px;'>\n"
        "          Les messages de notification (confirmations d'inscription, liste d'attente) peuvent être distribués.\n"
        "        </p>\n"
        "      </div>\n"
        "      <p style='margin-bottom: 0;'>Cordialement,<br><em>L'équipe Atelier Modèle Vivant</em></p>\n"
        "    </div>\n"
        "  </div>\n"
        "<div style='background-color: #f8f9fa; padding: 25px; text-align: center; font-family: Arial, sans-serif; font-size: 12px; color: #6c757d; border-top: 1px solid #eeeeee; max-width: 600px; margin: 0 auto; box-sizing: border-box;'>\n"
        "    <div style='margin: 0; padding: 0;'>Cet e-mail a été envoyé par l'Atelier Blanc.</div>\n"
        "    <!-- Votre bloc de désinscription Brevo -->\n"
        "    <div style='margin: 8px 0 0 0; padding: 0; font-size: 11px;'>\n"
        "        Pour ne plus recevoir nos e-mails, \n"
        "        <a href='{{unsubscribe}}' target='_blank' style='color: #007bff; text-decoration: none; font-weight: bold;'>cliquez ici pour vous désabonner</a>.\n"
        "    </div>\n"
        "</div>\n"
        "</body>\n"
        "</html>"
    )

    logger.info("Envoi d'un e-mail de test complet à %s...", recipient)
    return send_mail(
        to_emails=recipient,
        subject=subject,
        text_content=text_content,
        html_content=html_content,
        attachments=attachments,
        config=config,
        raise_exceptions=False
    )


# ---------------------------------------------------------------------------
# GESTION ASYNCHRONE DE L'ENVOI DE MAILS (QUEUE + WORKER D'ARRIÈRE-PLAN)
# ---------------------------------------------------------------------------

_mail_queue: "queue.Queue[Optional[dict]]" = queue.Queue()
_worker_thread: Optional[threading.Thread] = None
_worker_lock = threading.Lock()
_CALLBACK_REGISTRY: Dict[str, Callable] = {}


def register_mail_callback(
    name_or_func: Union[str, Callable],
    func: Optional[Callable] = None
) -> Union[Callable, Callable[[Callable], Callable]]:
    """
    Enregistre explicitement une fonction de callback par son nom
    afin qu'elle puisse être référencée par son nom sous forme de chaîne (str).
    Peut être utilisé comme fonction ou décorateur :

    @register_mail_callback
    def on_mail_sent(mail_id, status):
        print(f"Mail {mail_id} : {status}")

    ou avec un alias personnalisé :
    @register_mail_callback("mon_alias")
    def on_mail_sent(mail_id, status):
        ...

    ou par appel direct :
    register_mail_callback("on_mail_sent", on_mail_sent)
    """
    if func is None and callable(name_or_func):
        _CALLBACK_REGISTRY[name_or_func.__name__] = name_or_func
        return name_or_func
    elif isinstance(name_or_func, str) and func is None:
        def _decorator(target_func: Callable) -> Callable:
            _CALLBACK_REGISTRY[name_or_func] = target_func
            return target_func
        return _decorator
    elif isinstance(name_or_func, str) and callable(func):
        _CALLBACK_REGISTRY[name_or_func] = func
        return func
    elif callable(name_or_func):
        _CALLBACK_REGISTRY[name_or_func.__name__] = name_or_func
        return name_or_func
    else:
        raise ValueError("Usage : @register_mail_callback, @register_mail_callback('nom'), ou register_mail_callback('nom', func)")


def _resolve_callback(
    callback_ref: Union[Callable, str],
    caller_globals: Optional[dict] = None,
    caller_locals: Optional[dict] = None,
) -> Optional[Callable]:
    """
    Résout une référence de callback (Callable direct ou nom de fonction str)
    en inspectant successivement :
      1. L'objet lui-même si déjà callable
      2. Le registre explicite _CALLBACK_REGISTRY
      3. Le scope local de l'appelant (caller_locals)
      4. Le scope global du module appelant (caller_globals)
      5. Le module __main__
      6. Le module mail_notification courant
      7. Un import dynamique (ex: 'mon_module.ma_callback')
    """
    if callable(callback_ref):
        return callback_ref
    if not isinstance(callback_ref, str) or not callback_ref.strip():
        return None

    name = callback_ref.strip()

    # 1. Registre explicite
    if name in _CALLBACK_REGISTRY:
        return _CALLBACK_REGISTRY[name]

    # 2. Scope local de l'appelant
    if caller_locals and name in caller_locals and callable(caller_locals[name]):
        return caller_locals[name]

    # 3. Scope global du module appelant
    if caller_globals and name in caller_globals and callable(caller_globals[name]):
        return caller_globals[name]

    # 4. Scope du module __main__
    main_mod = sys.modules.get("__main__")
    if main_mod and hasattr(main_mod, name):
        attr = getattr(main_mod, name)
        if callable(attr):
            return attr

    # 5. Scope du module courant
    current_mod = sys.modules.get(__name__)
    if current_mod and hasattr(current_mod, name):
        attr = getattr(current_mod, name)
        if callable(attr):
            return attr

    # 6. Import dynamique (module.nom_fonction)
    if "." in name:
        try:
            mod_name, func_name = name.rsplit(".", 1)
            mod = importlib.import_module(mod_name)
            if hasattr(mod, func_name):
                attr = getattr(mod, func_name)
                if callable(attr):
                    return attr
        except Exception:
            pass

    return None


def _invoke_callback(
    callback_ref: Union[Callable, str],
    mail_id: Any,
    status: bool,
    error: Optional[Exception] = None,
    caller_globals: Optional[dict] = None,
    caller_locals: Optional[dict] = None,
) -> None:
    """
    Invoque de manière sécurisée la fonction de callback en adaptant
    les arguments à sa signature (mail_id, status, error optionnel).
    Gère aussi bien les callbacks synchrones que les coroutines asyncio.
    """
    func = _resolve_callback(callback_ref, caller_globals, caller_locals)
    if func is None:
        logger.warning(
            "Callback '%s' introuvable ou non appelable pour le mail_id '%s'.",
            callback_ref, mail_id
        )
        return

    try:
        sig = inspect.signature(func)
        params = list(sig.parameters.values())

        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
        has_var_pos = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)

        if has_var_pos or len(params) >= 3:
            res = func(mail_id, status, error)
        elif len(params) == 2:
            res = func(mail_id, status)
        elif len(params) == 1:
            res = func(mail_id)
        elif has_var_kw:
            res = func(mail_id=mail_id, status=status, error=error)
        else:
            res = func(mail_id, status)

        # Si la callback est une coroutine (async def), on l'exécute
        if inspect.iscoroutine(res):
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(res, loop)
            else:
                asyncio.run(res)

    except Exception as exc:
        logger.error(
            "Erreur lors de l'exécution de la callback '%s' pour mail_id '%s' : %s",
            callback_ref, mail_id, exc, exc_info=True
        )


def _mail_worker_loop() -> None:
    """
    Boucle de traitement du worker d'arrière-plan.
    Consomme les e-mails dans la queue FIFO les uns après les autres
    sans bloquer le thread principal (FastAPI ou Flet).
    """
    logger.info("Démarrage du worker d'envoi de mails en tâche de fond.")
    while True:
        try:
            item = _mail_queue.get()
            if item is None:
                # Sentinelle pour arrêt propre du worker
                _mail_queue.task_done()
                break

            mail_id = item["mail_id"]
            to_emails = item["to_emails"]
            subject = item["subject"]
            logger.info("Worker mail : traitement de l'envoi pour mail_id='%s' vers %s...", mail_id, to_emails)

            status = False
            error = None
            try:
                status = send_mail(
                    to_emails=to_emails,
                    subject=subject,
                    text_content=item["text_content"],
                    html_content=item.get("html_content"),
                    attachments=item.get("attachments"),
                    config=item.get("config"),
                    raise_exceptions=True
                )
            except Exception as exc:
                status = False
                error = exc
                logger.error("Échec de l'envoi pour mail_id='%s' : %s", mail_id, exc)

            # Notification via la callback
            cb_ref = item.get("callback")
            if cb_ref:
                _invoke_callback(
                    callback_ref=cb_ref,
                    mail_id=mail_id,
                    status=status,
                    error=error,
                    caller_globals=item.get("caller_globals"),
                    caller_locals=item.get("caller_locals"),
                )

        except Exception as exc:
            logger.critical("Erreur inattendue dans la boucle du worker mail : %s", exc, exc_info=True)
        finally:
            try:
                _mail_queue.task_done()
            except ValueError:
                pass

    logger.info("Arrêt du worker d'envoi de mails en tâche de fond.")


def _start_worker_if_needed() -> None:
    """
    Démarre le thread worker d'arrière-plan en mode daemon s'il n'est pas
    déjà actif. Le mode daemon garantit qu'il ne bloque pas la fermeture de l'application.
    """
    global _worker_thread
    with _worker_lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(
                target=_mail_worker_loop,
                name="MailNotificationWorker",
                daemon=True
            )
            _worker_thread.start()


def send_mail_async(
    mail_id: Union[str, int],
    to_emails: Union[str, List[str]],
    subject: str,
    text_content: str,
    html_content: Optional[str] = None,
    attachments: Optional[List[str]] = None,
    callback: Optional[Union[Callable, str]] = None,
    config: Optional[dict] = None,
) -> Union[str, int]:
    """
    Place une demande d'envoi d'e-mail dans une file d'attente (queue) et rend immédiatement la main.
    Un worker en tâche de fond traite les envois les uns après les autres sans bloquer
    le thread principal de FastAPI ou Flet.

    La fonction prend un identifiant `mail_id` et un nom de fonction de callback (ou callable)
    pour être notifié du statut de l'envoi du mail. Le `mail_id` est retourné dans la callback.

    Signature attendue de la callback :
      - callback(mail_id, status)
      - ou callback(mail_id, status, error=None)

    :param mail_id: Identifiant unique de l'envoi (renvoyé à la callback).
    :param to_emails: Adresse ou liste d'adresses e-mail des destinataires.
    :param subject: Sujet de l'e-mail.
    :param text_content: Contenu en texte brut (obligatoire).
    :param html_content: Contenu au format HTML (optionnel).
    :param attachments: Liste de chemins de fichiers à joindre (optionnel).
    :param callback: Nom de la fonction de callback (str) ou fonction appelable (Callable)
                     qui sera notifiée du statut de l'envoi avec le mail_id.
    :param config: Dictionnaire de configuration SMTP optionnel pour surcharger l'environnement.
    :return: Le mail_id fourni.
    """
    caller_globals = None
    caller_locals = None
    try:
        caller_frame = inspect.currentframe().f_back
        if caller_frame:
            caller_globals = caller_frame.f_globals
            caller_locals = caller_frame.f_locals
    except Exception:
        pass

    # Tolérance si callback est passé en 5ème argument positionnel
    if callback is None and html_content is not None:
        if callable(html_content):
            callback = html_content
            html_content = None
        elif isinstance(html_content, str) and not html_content.strip().startswith("<") and ("\n" not in html_content):
            resolved = _resolve_callback(html_content, caller_globals, caller_locals)
            if resolved is not None:
                callback = html_content
                html_content = None

    _start_worker_if_needed()

    task = {
        "mail_id": mail_id,
        "to_emails": to_emails,
        "subject": subject,
        "text_content": text_content,
        "html_content": html_content,
        "attachments": attachments,
        "callback": callback,
        "config": config,
        "caller_globals": caller_globals,
        "caller_locals": caller_locals,
    }

    _mail_queue.put(task)
    logger.debug(
        "Mail id '%s' enfilé avec succès. Taille de la file : %d",
        mail_id, _mail_queue.qsize()
    )
    return mail_id


def get_mail_queue_size() -> int:
    """Retourne le nombre de demandes d'envoi en attente dans la file."""
    return _mail_queue.qsize()


def wait_for_mail_queue(timeout: Optional[float] = None) -> bool:
    """
    Attend que tous les e-mails de la file d'attente soient traités.
    Pratique pour les tests ou les arrêts propres.

    :param timeout: Délai d'attente maximal en secondes (None pour bloquer jusqu'à épuisement).
    :return: True si la file est vide, False en cas de timeout.
    """
    if timeout is None:
        _mail_queue.join()
        return True

    deadline = threading.Event()
    def _waiter():
        _mail_queue.join()
        deadline.set()

    t = threading.Thread(target=_waiter, daemon=True)
    t.start()
    return deadline.wait(timeout=timeout)


def stop_mail_worker(wait: bool = True, timeout: Optional[float] = 5.0) -> None:
    """
    Arrête proprement le worker d'envoi d'e-mails.
    
    :param wait: Si True, attend la fin du thread worker.
    :param timeout: Délai d'attente maximal pour la terminaison du thread.
    """
    global _worker_thread
    with _worker_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            _mail_queue.put(None)
            if wait:
                _worker_thread.join(timeout=timeout)
            _worker_thread = None


if __name__ == "__main__":
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s"
    )

    if len(sys.argv) > 1:
        target_email = sys.argv[1]
        print(f"Lancement du test d'envoi d'e-mail vers : {target_email}")
        result = send_test_mail(target_email)
        if result:
            print("E-mail de test envoyé avec succès !")
            sys.exit(0)
        else:
            print("Échec de l'envoi de l'e-mail de test. Vérifiez les logs ci-dessus.")
            sys.exit(1)
    else:
        print("Usage: python mail_notification.py <destinataire@example.com>")
        cfg = get_smtp_config()
        masked_pwd = "***" if cfg.get("password") else None
        print(f"Configuration SMTP actuelle détectée : serveur={cfg.get('server')}, port={cfg.get('port')}, "
              f"user={cfg.get('user')}, pwd={masked_pwd}, from={cfg.get('from_email')}")

