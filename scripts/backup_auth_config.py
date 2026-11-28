#!/usr/bin/env python3
"""Respaldo de la configuración de Supabase Auth SIN secretos.

  dump FILE      Exporta (solo lectura):
                 - public_settings: GET {SUPABASE_URL}/auth/v1/settings (proveedores habilitados,
                   disable_signup, autoconfirm, SAML, passkeys).
                 - management_config: GET https://api.supabase.com/v1/projects/{ref}/config/auth
                   SOLO si existe SUPABASE_ACCESS_TOKEN (token de administración); si no, queda
                   null con el motivo. Todos los campos secretos se redactan antes de escribir.
  validate FILE  Valida estructura y que no quede ningún valor secreto sin redactar.
  selftest       Prueba la redacción y la validación con un config sintético.

Nunca imprime valores. Nunca escribe en Auth.
"""
import json, os, re, sys, urllib.parse, urllib.request

FORMAT = 1
SECRET_KEY_RE = re.compile(r"(secret|password|passwd|(^|_)pass($|_)|token|private|(^|_)key($|_)|api_key|"
                           r"smtp_user|hook_.*_(uri|secrets)|_dsn$|signing)", re.I)
# claves que contienen "key" pero no son secretas
SAFE_KEYS = {"external_apple_additional_client_ids", "saml_private_key_next_configured"}
REDACTED = "[REDACTED]"
NOT_AUTOMATIC = [
    "Secretos de clientes OAuth (Google, Azure, Yahoo…): viven en Doppler donexto/prd y en el panel de Supabase; se redactan aquí",
    "Contraseña/usuario SMTP de Auth: se redactan; recuperar desde el proveedor SMTP o Doppler",
    "Secretos de hooks de Auth y claves de firma JWT: no exportables sin exponerlos; regenerar o recuperar del panel",
    "Secretos de supabase_vault (vault.secrets): cifrados con la clave raíz del proyecto, no portables a otro Postgres",
    "Claves API del proyecto (anon/service/secret): pertenecen al proyecto; un proyecto nuevo emite las suyas",
]


def _get(url, headers):
    r = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(r, timeout=60) as resp:
        return json.loads(resp.read())


def redact(obj, path="", found=None):
    found = [] if found is None else found
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            if k not in SAFE_KEYS and SECRET_KEY_RE.search(k) and v not in (None, "", False, [], {}) and not isinstance(v, bool):
                out[k] = REDACTED; found.append(p)
            else:
                out[k] = redact(v, p, found)
        return out
    if isinstance(obj, list):
        return [redact(v, f"{path}[]", found) for v in obj]
    return obj


def dump(fn):
    base = os.environ["SUPABASE_URL"].rstrip("/"); key = os.environ["SUPABASE_SECRET_KEY"]
    ref = urllib.parse.urlparse(base).hostname.split(".")[0]
    pub = _get(f"{base}/auth/v1/settings", {"apikey": key})
    tok = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
    mgmt, reason = None, None
    if tok:
        try:
            mgmt = _get(f"https://api.supabase.com/v1/projects/{ref}/config/auth", {"Authorization": f"Bearer {tok}"})
        except Exception as e:  # noqa: BLE001
            reason = f"Management API falló: {type(e).__name__} {getattr(e, 'code', '')}".strip()
    else:
        reason = "SUPABASE_ACCESS_TOKEN no configurado: configuración completa de Auth (site_url, redirect URLs, SMTP, plantillas, JWT, rate limits) NO exportada"
    red = []
    doc = {"format": FORMAT, "project_ref": ref,
           "public_settings": redact(pub, "public_settings", red),
           "management_config": redact(mgmt, "management_config", red) if mgmt is not None else None,
           "management_config_reason": reason,
           "redacted_fields": sorted(red),
           "db_side_in_db_dump": ["auth.users", "auth.identities", "auth.sso_providers", "auth.saml_providers",
                                  "auth.mfa_factors", "auth.flow_state", "auth.refresh_tokens", "auth.sessions"],
           "not_automatic": NOT_AUTOMATIC}
    with open(fn, "w") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
    print(f"auth config dump OK public_settings_keys={len(pub)} management_config={'sí' if mgmt is not None else 'no'} redactados={len(red)}")
    return doc


def validate(fn):
    d = json.load(open(fn)); errs = []
    if d.get("format") != FORMAT: errs.append("format")
    ps = d.get("public_settings")
    if not isinstance(ps, dict): errs.append("public_settings no es objeto")
    else:
        for k in ("external", "disable_signup", "mailer_autoconfirm"):
            if k not in ps: errs.append(f"falta public_settings.{k}")
        if not isinstance(ps.get("external"), dict): errs.append("external no es objeto")
    mc = d.get("management_config")
    if mc is None and not d.get("management_config_reason"): errs.append("management_config null sin motivo")
    leaks = []
    def walk(o, p=""):
        if isinstance(o, dict):
            for k, v in o.items():
                q = f"{p}.{k}" if p else k
                if k not in SAFE_KEYS and SECRET_KEY_RE.search(k) and v not in (None, "", False, [], {}, REDACTED) and not isinstance(v, bool):
                    leaks.append(q)
                walk(v, q)
        elif isinstance(o, list):
            for v in o: walk(v, p + "[]")
    walk({"public_settings": ps, "management_config": mc})
    if leaks: errs.append(f"{len(leaks)} campos secretos sin redactar")
    print(f"auth config validate {'OK' if not errs else 'FALLA'} proveedores_externos={len((ps or {}).get('external', {}))} "
          f"management_config={'sí' if mc else 'no'} errores={errs}")
    return not errs


def selftest():
    import tempfile
    cfg = {"site_url": "https://app.example", "uri_allow_list": "https://a,https://b", "jwt_exp": 3600,
           "smtp_host": "smtp.x", "smtp_user": "u", "smtp_pass": "p", "external_google_enabled": True,
           "external_google_client_id": "cid", "external_google_secret": "s3cr3t",
           "hook_custom_access_token_uri": "pg-functions://x", "hook_custom_access_token_secrets": "v1,whsec",
           "security_captcha_secret": "c", "sms_twilio_auth_token": "t", "mailer_templates_invite_content": "<p>hola</p>"}
    r = []; red = redact(cfg, "", r)
    for k in ("smtp_pass", "smtp_user", "external_google_secret", "hook_custom_access_token_secrets",
              "hook_custom_access_token_uri", "security_captcha_secret", "sms_twilio_auth_token"):
        assert red[k] == REDACTED, k
    for k in ("site_url", "uri_allow_list", "jwt_exp", "external_google_client_id", "mailer_templates_invite_content"):
        assert red[k] == cfg[k], k
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"format": 1, "public_settings": {"external": {"google": True}, "disable_signup": False, "mailer_autoconfirm": False},
                   "management_config": red}, f)
    assert validate(f.name)
    bad = json.load(open(f.name)); bad["management_config"]["smtp_pass"] = "fuga"; json.dump(bad, open(f.name, "w"))
    assert not validate(f.name)
    print("SELFTEST OK (redacción de 7 secretos, campos no secretos intactos, fuga detectada)")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["dump"]: dump(a[1])
    elif a[:1] == ["validate"]: sys.exit(0 if validate(a[1]) else 1)
    elif a[:1] == ["selftest"]: selftest()
    else: sys.exit(__doc__)
