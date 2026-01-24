"""
utils.py - Validateurs et utilitaires pour Smart Assurance Validator
Support Maroc + France
"""

import re
from difflib import SequenceMatcher
from datetime import datetime


# ============ VALIDATEURS DE FORMAT ============

def validate_iban(iban_str: str) -> tuple:
    """
    Vérifie la validité d'un IBAN (checksum + format).
    Support : IBAN internationaux (FR, MA, etc.)
    Retourne : (is_valid, message)
    """
    if not iban_str:
        return False, "IBAN vide"
    
    iban = iban_str.replace(" ", "").upper()
    
    # Format IBAN: 2 lettres pays + 2 chiffres clé + jusqu'à 30 caractères
    if not re.match(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{1,30}$", iban):
        return False, f"Format IBAN invalide : {iban}"
    
    # Checksum IBAN (ISO 7064 mod 97)
    try:
        # Déplacer les 4 premiers caractères à la fin
        rearranged = iban[4:] + iban[:4]
        # Remplacer lettres par chiffres (A=10, B=11, ..., Z=35)
        numeric = ""
        for char in rearranged:
            if char.isdigit():
                numeric += char
            else:
                numeric += str(ord(char) - ord('A') + 10)
        
        # Vérifier que mod 97 = 1
        if int(numeric) % 97 == 1:
            return True, "IBAN valide"
        else:
            return False, "Checksum IBAN invalide"
    except Exception as e:
        return False, f"Erreur vérification IBAN : {str(e)}"


def validate_cin_morocco(cin_str: str) -> tuple:
    """
    Vérifie format CIN Maroc : 7 chiffres + 1-2 lettres
    Exemple : 1234567AB ou 1234567A
    """
    if not cin_str:
        return False, "CIN vide"
    
    cin = cin_str.strip().upper()
    
    # Pattern : 7-8 chiffres + 1-2 lettres (optionnel le dernier)
    if re.match(r"^[0-9]{7,8}[A-Z]{0,2}$", cin):
        return True, "CIN Maroc valide"
    else:
        return False, f"Format CIN Maroc invalide : {cin} (attendu: 7-8 chiffres + lettres)"


def validate_cin_france(cin_str: str) -> tuple:
    """
    Vérifie format numéro de pièce France : 13-15 chiffres (CNIS)
    ou format passeport
    """
    if not cin_str:
        return False, "Pièce d'identité vide"
    
    cin = cin_str.replace(" ", "")
    
    if re.match(r"^[0-9]{13,15}$", cin):
        return True, "Pièce d'identité France valide"
    elif re.match(r"^[0-9]{9}[A-Z]{2}[0-9]{2}$", cin):  # Passeport pattern
        return True, "Passeport France valide"
    else:
        return False, f"Format pièce d'identité France invalide : {cin}"


def validate_date_format(date_str: str) -> tuple:
    """
    Vérifie qu'une date est au format JJ/MM/AAAA ou JJ-MM-AAAA
    Retourne : (is_valid, formatted_date)
    """
    if not date_str:
        return False, "Date vide"
    
    date_str = date_str.strip()
    
    for fmt in ["%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"]:
        try:
            parsed = datetime.strptime(date_str, fmt)
            formatted = parsed.strftime("%d/%m/%Y")
            return True, formatted
        except ValueError:
            continue
    
    return False, f"Format date invalide : {date_str} (attendu: JJ/MM/AAAA)"


def validate_dates_coherence(start_date_str: str, end_date_str: str) -> tuple:
    """
    Vérifie que date_début < date_fin
    Retourne : (is_coherent, message)
    """
    is_valid_start, formatted_start = validate_date_format(start_date_str)
    is_valid_end, formatted_end = validate_date_format(end_date_str)
    
    if not is_valid_start:
        return False, f"Date début invalide : {start_date_str}"
    if not is_valid_end:
        return False, f"Date fin invalide : {end_date_str}"
    
    try:
        start = datetime.strptime(formatted_start, "%d/%m/%Y")
        end = datetime.strptime(formatted_end, "%d/%m/%Y")
        
        if start < end:
            return True, "Dates cohérentes"
        else:
            return False, f"Incohérence : date_début ({formatted_start}) >= date_fin ({formatted_end})"
    except Exception as e:
        return False, f"Erreur comparaison dates : {str(e)}"


# ============ MATCHING & FUZZY ============

def fuzzy_match_name(name1: str, name2: str, threshold: float = 0.8) -> tuple:
    """
    Compare 2 noms avec tolérance (fuzzy matching)
    Retourne : (match, score_0_to_1)
    """
    if not name1 or not name2:
        return False, 0.0
    
    # Normaliser : minuscule, supprimer accents/espaces
    def normalize(s):
        s = s.lower().strip()
        # Supprimer accents simples
        replacements = {
            'é': 'e', 'è': 'e', 'ê': 'e',
            'à': 'a', 'â': 'a',
            'ù': 'u', 'û': 'u',
            'ô': 'o', 'ö': 'o',
            'ç': 'c', 'î': 'i',
            ' ': ''
        }
        for old, new in replacements.items():
            s = s.replace(old, new)
        return s
    
    n1 = normalize(name1)
    n2 = normalize(name2)
    
    score = SequenceMatcher(None, n1, n2).ratio()
    match = score >= threshold
    
    return match, score


def match_identity_across_docs(doc1_name: str, doc1_cin: str, 
                                doc2_name: str, doc2_cin: str) -> dict:
    """
    Matche identité entre 2 documents (ex: CIN vs Contrat)
    Retourne : {
        'name_match': bool,
        'name_score': float,
        'cin_exact_match': bool,
        'overall_match': bool,
        'details': str
    }
    """
    name_match, name_score = fuzzy_match_name(doc1_name, doc2_name, threshold=0.75)
    cin_exact = (doc1_cin.strip().upper() == doc2_cin.strip().upper()) if doc1_cin and doc2_cin else False
    
    overall = (name_match and name_score > 0.85) or cin_exact
    
    details = f"Nom: {name_score:.2%}, CIN: {'✓' if cin_exact else '✗'}"
    
    return {
        'name_match': name_match,
        'name_score': name_score,
        'cin_exact_match': cin_exact,
        'overall_match': overall,
        'details': details
    }


# ============ PARSING ============

def extract_iban_from_text(text: str) -> list:
    """
    Extrait tous les IBAN potentiels du texte
    Pattern : 2 lettres + 2 chiffres + alphanumérique
    """
    pattern = r"[A-Z]{2}[0-9]{2}[A-Z0-9]{1,30}"
    ibans = re.findall(pattern, text.replace(" ", ""))
    return list(set(ibans))  # Déduplicate


def extract_rib_from_text(text: str) -> list:
    """
    Extrait tous les RIB potentiels du texte (France)
    RIB = 5 chiffres (banque) + 5 (guichet) + 11 (compte) + 2 (clé) = 23 chiffres
    """
    pattern = r"\b[0-9]{23}\b"
    ribs = re.findall(pattern, text)
    return list(set(ribs))


def extract_cin_candidates(text: str, country: str = "MAROC") -> list:
    """
    Extrait candidats CIN/pièce d'identité du texte
    """
    if country.upper() == "MAROC":
        # CIN Maroc: 7-8 chiffres + 0-2 lettres
        pattern = r"\b[0-9]{7,8}[A-Z]{0,2}\b"
    else:
        # France: 13-15 chiffres ou passeport
        pattern = r"\b[0-9]{13,15}\b|[0-9]{9}[A-Z]{2}[0-9]{2}"
    
    candidates = re.findall(pattern, text)
    return list(set(candidates))


# ============ SCORE & RISK ============

def calculate_document_risk_score(
    has_valid_format: bool,
    has_tampering: bool,
    ocr_confidence: float = 0.8,
    format_errors: int = 0
) -> dict:
    """
    Calcule score de risque détaillé pour 1 document
    Retourne : {
        'risk_score': 0-100 (100 = sûr, 0 = rejeter),
        'breakdown': dict,
        'recommendation': str
    }
    """
    score = 100
    breakdown = {}
    
    # Format valide : +20 pts
    if has_valid_format:
        breakdown['format_valid'] = 20
    else:
        score -= 30
        breakdown['format_invalid'] = -30
    
    # Fraude suspecte : -40 pts
    if has_tampering:
        score -= 40
        breakdown['tampering_detected'] = -40
    
    # Confiance OCR : ajuster par [-10, +10] basé sur confiance
    ocr_adjustment = int((ocr_confidence - 0.7) * 50)  # [-10, 30]
    score += ocr_adjustment
    breakdown['ocr_confidence_adjustment'] = ocr_adjustment
    
    # Erreurs de format : -5 par erreur
    score -= (format_errors * 5)
    breakdown['format_errors'] = -format_errors * 5
    
    # Clamper entre 0 et 100
    final_score = max(0, min(100, score))
    
    # Recommandation
    if final_score >= 90:
        rec = "AUTO-ACCEPTÉ (Confiance haute)"
    elif final_score >= 70:
        rec = "RÉVISION HUMAINE (Confiance moyenne)"
    else:
        rec = "REJETER (Confiance basse)"
    
    return {
        'risk_score': final_score,
        'breakdown': breakdown,
        'recommendation': rec
    }
