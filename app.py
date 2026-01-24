import streamlit as st
import os, shutil, json, hashlib, logging
from datetime import datetime
from validator import InsuranceValidator
import sqlite3

# Configuration du logging structuré
os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    filename="logs/audit.log",
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration des dossiers
VALID_DIR = "validated_docs"
REVIEW_DIR = "review_needed"
INVALID_DIR = "invalid_docs"
os.makedirs(VALID_DIR, exist_ok=True)
os.makedirs(REVIEW_DIR, exist_ok=True)
os.makedirs(INVALID_DIR, exist_ok=True)

# Initialiser la DB SQLite pour l'audit
def init_audit_db():
    """Crée la table d'audit si elle n'existe pas"""
    conn = sqlite3.connect("audit_trail.db")
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS dossiers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_name TEXT,
            file_hash TEXT UNIQUE,
            timestamp TEXT,
            score INTEGER,
            is_valid BOOLEAN,
            verdict TEXT,
            reason TEXT
        )
    """)
    conn.commit()
    conn.close()

init_audit_db()

# ============ HELPER FUNCTIONS ============

def parse_bool(value):
    """Convertit une valeur en booléen robustement (corrige BUG #2)"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in ["true", "1", "yes"]
    return bool(value)

def compute_file_hash(file_path: str) -> str:
    """Calcule SHA256 du fichier pour l'audit"""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            sha256.update(chunk)
    return sha256.hexdigest()

def save_to_audit_db(file_name, file_hash, score, is_valid, verdict, reason):
    """Enregistre la décision dans l'audit trail"""
    conn = sqlite3.connect("audit_trail.db")
    c = conn.cursor()
    timestamp = datetime.now().isoformat()
    try:
        c.execute("""
            INSERT INTO dossiers (file_name, file_hash, timestamp, score, is_valid, verdict, reason)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (file_name, file_hash, timestamp, score, is_valid, verdict, reason))
        conn.commit()
        logger.info(f"Dossier enregistré : {file_name} | Score: {score} | Verdict: {verdict}")
    except sqlite3.IntegrityError:
        logger.warning(f"Doublon détecté : {file_hash}")
    finally:
        conn.close()

st.set_page_config(page_title="Capgemini AI Auditor", layout="wide", page_icon="🛡️")

# --- Interface Utilisateur ---
st.title("🛡️ Capgemini Smart Assurance Validator")
st.markdown("### Système d'Audit Intelligent et Détection de Fraude - Maroc")
st.info("Ce système traite les dossiers d'épargne-vie succession avec validation RIB, bénéficiaire et détection de fraude.")

# Initialisation du validateur
@st.cache_resource
def get_validator():
    return InsuranceValidator()

validator = get_validator()

# Upload des documents
uploaded_files = st.file_uploader("Déposez vos documents ici (PDF, PNG, JPG)", accept_multiple_files=True)

if st.button("Lancer l'Audit IA", type="primary"):
    if not uploaded_files:
        st.warning("Veuillez uploader au moins un document.")
    else:
        for f in uploaded_files:
            # Limitation de taille (50MB max) - Corrige limites upload
            if f.size > 50 * 1024 * 1024:
                st.error(f"❌ {f.name} dépasse 50MB - REJETÉ")
                logger.error(f"Fichier trop volumineux : {f.name}")
                continue
            
            # Sauvegarde temporaire
            path = f"temp_{f.name}"
            with open(path, "wb") as tmp:
                tmp.write(f.getbuffer())
            
            try:
                file_hash = compute_file_hash(path)  # Fingerprint SHA256
                
                with st.spinner(f"Analyse en cours : {f.name}..."):
                    # 1. Extraction et Analyse technique
                    text, struct, tech_report = validator.extract_all(path)
                    
                    # 2. Validation Groq (IA)
                    result = validator.validate_with_groq(text, struct, tech_report)
                    
                    # Corriger le booléen (BUG #2)
                    is_valid_bool = parse_bool(result.get("is_valid", False))
                    score = result.get("score", 0)
                    verdict = result.get("verdict_technique", "INCONNU")
                    reason = result.get("reason", "Pas d'explication disponible")
                    
                    # --- DÉCISION AUTOMATIQUE ---
                    # BUG #4 : Fraude = Rejet automatique (avant vérification score)
                    if tech_report.get("potential_tampering"):
                        st.error(f"🚩 **FRAUDE DÉTECTÉE - Document rejeté automatiquement**")
                        st.warning(f"Outil suspect détecté : {tech_report.get('editor_detected', 'Inconnu')}")
                        dest_path = os.path.join(INVALID_DIR, f.name)
                        shutil.copy(path, dest_path)
                        save_to_audit_db(f.name, file_hash, 0, False, "FRAUDE", f"Métadonnées suspectes : {tech_report.get('editor_detected')}")
                    
                    # BUG #3 : Cohérence score/is_valid avec seuil 90
                    elif score >= 90:
                        # AUTO-ACCEPT (seuil élevé = haute fiabilité)
                        st.success(f"### ✅ ACCEPTÉ AUTOMATIQUEMENT\n**Score : {score}%**")
                        dest_path = os.path.join(VALID_DIR, f.name)
                        shutil.copy(path, dest_path)
                        save_to_audit_db(f.name, file_hash, score, True, "AUTO-ACCEPTÉ", reason)
                    
                    else:
                        # HUMAN REVIEW (score < 90 = vérification humaine)
                        st.warning(f"### ⚠️ RÉVISION HUMAINE REQUISE\n**Score : {score}%**")
                        dest_path = os.path.join(REVIEW_DIR, f.name)
                        shutil.copy(path, dest_path)
                        save_to_audit_db(f.name, file_hash, score, False, "HUMAN-REVIEW", reason)
                    
                    # --- Affichage détaillé des résultats ---
                    st.divider()
                    col_status, col_details = st.columns([1, 2])
                    
                    with col_status:
                        st.subheader("📋 Statut")
                        st.metric("Score global", f"{score}/100")
                    
                    with col_details:
                        st.subheader(f"📄 Analyse : {f.name}")
                        st.write(f"**Verdict Technique :** `{verdict}`")
                        
                        country = result.get('country', 'Non détecté')
                        doc_type = result.get('doc_type', 'Non identifié')
                        if country != 'Non détecté':
                            st.caption(f"📍 **Pays :** {country.upper()} | 📑 **Type :** {doc_type}")
                        
                        # Affichage des champs extraits ESSENTIELS (RIB + Bénéficiaire prioritaires)
                        extracted = result.get("extracted_data", {})
                        dates = result.get("dates_extracted", {})
                        format_val = result.get("format_validation", {})
                        
                        st.subheader("🎯 Données Essentielles Extraites")
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            st.info(f"**Assureur :** {extracted.get('insurer', 'N/A')}")
                            st.write(f"**Contrat :** {extracted.get('policy_number', 'N/A')}")
                        with col2:
                            st.warning(f"**Bénéficiaire :** {extracted.get('beneficiary_name', 'N/A')}")
                            st.write(f"**CIN Bénéf. :** {extracted.get('beneficiary_cin', 'N/A')}")
                        
                        st.subheader("💰 Paiement & Compte")
                        rib = extracted.get('beneficiary_rib', 'N/A')
                        rib_valid = format_val.get('rib_format_valid', False)
                        if rib != 'N/A':
                            st.write(f"**RIB/IBAN :** {rib}")
                            st.caption(f"Format valide : {'✅' if rib_valid else '❌'}")
                        st.write(f"**Montant :** {extracted.get('amount', 'N/A')}")
                        
                        st.subheader("📅 Validité")
                        st.write(f"**Du :** {dates.get('start_date', '?')} | **Au :** {dates.get('end_date', '?')}")
                        dates_coh = dates.get('dates_coherent', False)
                        st.caption(f"Cohérence temporelle : {'✅' if dates_coh else '❌'}")
                        
                        with st.expander("🔍 Détails Techniques & Audit", expanded=False):
                            st.json({
                                "hash_fichier": file_hash[:16] + "...",
                                "metadata_suspecte": tech_report.get("suspicious_metadata"),
                                "polices_detaillees": tech_report.get("font_count"),
                                "fraude_potentielle": tech_report.get("potential_tampering"),
                                "pages": struct.get("page_count"),
                                "raison_decision": reason
                            })
            
            except Exception as e:
                st.error(f"❌ Erreur traitement {f.name} : {str(e)}")
                logger.error(f"Erreur traitement {f.name} : {str(e)}")
            
            finally:
                # BUG #5 : Nettoyage complet du fichier temporaire
                if os.path.exists(path):
                    os.remove(path)

# Barre latérale pour le suivi
st.sidebar.title("📊 Tableau de bord")
st.sidebar.write(f"✅ **Documents acceptés :** {len(os.listdir(VALID_DIR)) if os.path.exists(VALID_DIR) else 0}")
st.sidebar.write(f"⏳ **En révision :** {len(os.listdir(REVIEW_DIR)) if os.path.exists(REVIEW_DIR) else 0}")
st.sidebar.write(f"❌ **Rejetés :** {len(os.listdir(INVALID_DIR)) if os.path.exists(INVALID_DIR) else 0}")

if st.sidebar.button("🗑️ Vider tous les dossiers"):
    for d in [VALID_DIR, REVIEW_DIR, INVALID_DIR]:
        for filename in os.listdir(d):
            os.remove(os.path.join(d, filename))
    st.rerun()

if st.sidebar.button("📋 Voir audit trail"):
    st.sidebar.subheader("Historique Décisions")
    conn = sqlite3.connect("audit_trail.db")
    c = conn.cursor()
    c.execute("SELECT file_name, timestamp, score, verdict FROM dossiers ORDER BY timestamp DESC LIMIT 20")
    for row in c.fetchall():
        st.sidebar.caption(f"{row[0]} | {row[2]}/100 | {row[3]}")
    conn.close()
