import os
import smtplib
import ssl
import logging
import mimetypes
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import List, Union, Optional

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
        msg.set_content(text_content or "")

        # Version HTML alternative si fournie
        if html_content:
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
        "L'équipe Atelier Modèle Vivant"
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

