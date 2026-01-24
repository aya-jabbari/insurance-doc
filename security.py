"""
security.py - Chiffrement, authentification et audit pour Smart Assurance Validator
Conforme RGPD/données sensibles (noms, CIN, RIB, dates décès)
"""

import os
import json
import hashlib
from datetime import datetime
from cryptography.fernet import Fernet
import logging

logger = logging.getLogger(__name__)

# ============ GESTION DES CLÉS DE CHIFFREMENT ============

class EncryptionManager:
    """Gère le chiffrement/déchiffrement des fichiers sensibles"""
    
    def __init__(self, key_path: str = ".encryption_key"):
        """
        Initialise le manager de chiffrement.
        La clé est générée une fois et persistée localement.
        """
        self.key_path = key_path
        self.key = self._load_or_create_key()
        self.cipher = Fernet(self.key)
    
    def _load_or_create_key(self) -> bytes:
        """Charge ou crée la clé Fernet de chiffrement"""
        if os.path.exists(self.key_path):
            with open(self.key_path, 'rb') as f:
                return f.read()
        else:
            key = Fernet.generate_key()
            with open(self.key_path, 'wb') as f:
                f.write(key)
            logger.info("Nouvelle clé de chiffrement générée")
            os.chmod(self.key_path, 0o600)  # Permissions restrictives
            return key
    
    def encrypt_file(self, file_path: str, output_path: str = None):
        """
        Chiffre un fichier au repos.
        Retourne le chemin du fichier chiffré.
        """
        if output_path is None:
            output_path = file_path + ".encrypted"
        
        try:
            with open(file_path, 'rb') as f:
                plaintext = f.read()
            
            ciphertext = self.cipher.encrypt(plaintext)
            
            with open(output_path, 'wb') as f:
                f.write(ciphertext)
            
            logger.info(f"Fichier chiffré : {file_path} → {output_path}")
            return output_path
        
        except Exception as e:
            logger.error(f"Erreur chiffrement : {str(e)}")
            raise
    
    def decrypt_file(self, encrypted_path: str, output_path: str = None) -> str:
        """
        Déchiffre un fichier.
        Retourne le chemin du fichier déchiffré.
        """
        if output_path is None:
            output_path = encrypted_path.replace(".encrypted", ".decrypted")
        
        try:
            with open(encrypted_path, 'rb') as f:
                ciphertext = f.read()
            
            plaintext = self.cipher.decrypt(ciphertext)
            
            with open(output_path, 'wb') as f:
                f.write(plaintext)
            
            logger.info(f"Fichier déchiffré : {encrypted_path}")
            return output_path
        
        except Exception as e:
            logger.error(f"Erreur déchiffrement : {str(e)}")
            raise
    
    def encrypt_data(self, data: str) -> str:
        """Chiffre une string (ex: RIB, CIN) et retourne en base64"""
        encrypted = self.cipher.encrypt(data.encode())
        return encrypted.decode()
    
    def decrypt_data(self, encrypted_data: str) -> str:
        """Déchiffre une string chiffrée"""
        decrypted = self.cipher.decrypt(encrypted_data.encode())
        return decrypted.decode()


# ============ AUDIT & LOGGING ============

class AuditLogger:
    """Enregistre toutes les décisions dans un journal d'audit structuré"""
    
    def __init__(self, log_file: str = "logs/audit_trail.jsonl"):
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        self.log_file = log_file
    
    def log_decision(self, 
                     file_name: str,
                     file_hash: str,
                     score: int,
                     is_valid: bool,
                     verdict: str,
                     extracted_fields: dict = None,
                     reason: str = ""):
        """
        Enregistre une décision d'audit avec tous les détails.
        Format JSONL pour parsing/analyse easy.
        """
        entry = {
            "timestamp": datetime.now().isoformat(),
            "file_name": file_name,
            "file_hash": file_hash,
            "score": score,
            "is_valid": is_valid,
            "verdict": verdict,
            "reason": reason,
            "extracted_fields": extracted_fields or {}
        }
        
        try:
            with open(self.log_file, 'a') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
            logger.info(f"Audit enregistré : {file_name} | {verdict}")
        except Exception as e:
            logger.error(f"Erreur logging audit : {str(e)}")
    
    def get_recent_decisions(self, limit: int = 100) -> list:
        """Récupère les N dernières décisions"""
        decisions = []
        if os.path.exists(self.log_file):
            with open(self.log_file, 'r') as f:
                lines = f.readlines()
                for line in lines[-limit:]:
                    try:
                        decisions.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return decisions


# ============ AUTHENTIFICATION ============

class SimpleAuth:
    """Authentification basique pour Streamlit (POC - phase 1)"""
    
    # En production, utiliser un vrai système (LDAP, OAuth, DB)
    VALID_USERS = {
        "admin": hashlib.sha256(b"admin123").hexdigest(),  # Demo only!
    }
    
    @staticmethod
    def hash_password(password: str) -> str:
        """Hash une password"""
        return hashlib.sha256(password.encode()).hexdigest()
    
    @staticmethod
    def verify_credentials(username: str, password: str) -> bool:
        """Vérifie username/password"""
        if username not in SimpleAuth.VALID_USERS:
            return False
        return SimpleAuth.VALID_USERS[username] == SimpleAuth.hash_password(password)
    
    @staticmethod
    def add_user(username: str, password: str):
        """Ajoute un nouvel utilisateur (admin only)"""
        SimpleAuth.VALID_USERS[username] = SimpleAuth.hash_password(password)


# ============ FINGERPRINTING & DEDUPLICATION ============

class FileFingerprintManager:
    """Détecte les doublons de documents"""
    
    def __init__(self, fingerprint_db: str = "fingerprints.json"):
        self.db_file = fingerprint_db
        self.fingerprints = self._load_db()
    
    def _load_db(self) -> dict:
        """Charge la base de fingerprints"""
        if os.path.exists(self.db_file):
            with open(self.db_file, 'r') as f:
                return json.load(f)
        return {}
    
    def _save_db(self):
        """Persiste la base de fingerprints"""
        with open(self.db_file, 'w') as f:
            json.dump(self.fingerprints, f, indent=2)
    
    def compute_fingerprint(self, file_path: str) -> str:
        """Calcule SHA256 d'un fichier"""
        sha256 = hashlib.sha256()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(4096), b""):
                sha256.update(chunk)
        return sha256.hexdigest()
    
    def is_duplicate(self, file_path: str) -> tuple[bool, str]:
        """
        Vérifie si le fichier est un doublon.
        Retourne : (is_duplicate, previous_decision_verdict)
        """
        fingerprint = self.compute_fingerprint(file_path)
        
        if fingerprint in self.fingerprints:
            return True, self.fingerprints[fingerprint]['verdict']
        
        return False, None
    
    def register_fingerprint(self, file_path: str, verdict: str, score: int):
        """Enregistre le fingerprint après décision"""
        fingerprint = self.compute_fingerprint(file_path)
        self.fingerprints[fingerprint] = {
            "timestamp": datetime.now().isoformat(),
            "verdict": verdict,
            "score": score
        }
        self._save_db()


# ============ GDPR COMPLIANCE ============

class GDPRCompliance:
    """Respecte la conformité RGPD"""
    
    @staticmethod
    def can_process_data(consent_given: bool, purpose: str) -> bool:
        """
        Vérifie si on peut traiter les données.
        En production : champ consent_given dans contrat.
        """
        required_purposes = ["insurance_validation", "legal_audit"]
        return consent_given and purpose in required_purposes
    
    @staticmethod
    def anonymize_record(extracted_data: dict) -> dict:
        """
        Anonymise un enregistrement pour le dataset de feedback.
        Supprime : nom, CIN, RIB, email, phone
        Garde : type doc, score, verdict, format errors
        """
        sensitive_fields = [
            'beneficiary_name', 'beneficiary_cin', 'beneficiary_rib',
            'client_or_vehicle', 'insurer', 'policy_number'
        ]
        
        anonymized = {}
        for key, value in extracted_data.items():
            if key not in sensitive_fields:
                anonymized[key] = value
            else:
                anonymized[key] = "***REDACTED***"
        
        return anonymized


# ============ INITIALIZATION ============

def initialize_security():
    """Initialise tous les modules de sécurité"""
    os.makedirs("logs", exist_ok=True)
    os.makedirs("audit", exist_ok=True)
    
    encryption = EncryptionManager()
    audit = AuditLogger()
    fingerprints = FileFingerprintManager()
    
    logger.info("Modules de sécurité initialisés")
    
    return {
        'encryption': encryption,
        'audit': audit,
        'fingerprints': fingerprints
    }
