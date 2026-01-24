import os
import fitz  # PyMuPDF
import easyocr
import json
import groq
from groq import Groq
from dotenv import load_dotenv
from datetime import datetime
from utils import validate_iban, validate_cin_morocco, validate_date_format, validate_dates_coherence

load_dotenv()

class InsuranceValidator:
    def __init__(self):
        # Support du français et de l'anglais
        self.reader = easyocr.Reader(['fr', 'en'])
        
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError("GROQ_API_KEY non trouvée ! Vérifiez votre fichier .env.")
        self.client = Groq(api_key=api_key)
        self.groq_timeout = 30  # Timeout API de 30 secondes

    def analyze_technical_integrity(self, doc, file_path):
        """Couche C : Détection de fraude visuelle et métadonnées."""
        metadata = doc.metadata
        
        # Détection des outils de modification suspects
        fraud_tools = ['canva', 'photoshop', 'illustrator', 'gimp', 'inkscape', 'adobe acrobat pro']
        creator = (metadata.get('creator') or "").lower()
        producer = (metadata.get('producer') or "").lower()
        is_suspicious_tool = any(tool in creator or tool in producer for tool in fraud_tools)
        
        # Analyse des polices (réduit le seuil de 6 à 8 pour moins de faux positifs)
        fonts = []
        for page in doc:
            fonts.extend([f[3] for f in page.get_fonts()])
        unique_fonts = set(fonts)
        
        return {
            "suspicious_metadata": is_suspicious_tool,
            "editor_detected": creator if creator else producer,
            "font_count": len(unique_fonts),
            "potential_tampering": is_suspicious_tool or len(unique_fonts) > 8  # Changé de 6 à 8
        }

    def extract_all(self, file_path):
        """Extraction du texte, de la structure et de l'intégrité technique."""
        text_results = []
        structure = {"has_images": False, "page_count": 0, "has_tables": False}
        
        doc = fitz.open(file_path)
        structure["page_count"] = len(doc)
        
        # 1. Analyse Technique (Fraude)
        tech_report = self.analyze_technical_integrity(doc, file_path)
        
        # 2. Analyse Structurelle et OCR
        for page in doc:
            if len(page.get_images()) > 0: structure["has_images"] = True
            if len(page.get_drawings()) > 10: structure["has_tables"] = True
            
            pix = page.get_pixmap()
            text_results.extend(self.reader.readtext(pix.tobytes("png"), detail=0))
        
        return " ".join(text_results), structure, tech_report

    def validate_with_groq(self, text, structure, tech_report):
        """
        Analyse de conformité et validation métier MAROC-FOCUSED.
        Extraire RIB, bénéficiaire, et validation dates stricte.
        Timeout : 30 secondes
        """
        
        # Prompt optimisé pour Maroc + extraction RIB/bénéficiaire
        prompt = f"""
        RÔLE : Auditeur Expert Assurance - Marché MAROCAIN (Marché prioritaire).

        DONNÉES TECHNIQUES :
        - Structure : {structure}
        - Alertes Fraude : {tech_report['potential_tampering']} (Outil détecté : {tech_report['editor_detected']})
        - Nombre de polices distinctes : {tech_report['font_count']}
        
        TEXTE EXTRAIT DU DOCUMENT :
        {text[:4000]}
        
        MISSION : Analyser ce document d'assurance (priorité MAROC) et extraire les champs ESSENTIELS.

        CONTEXTE DOCUMENTAIRE MAROC :
        - Documents courants : Attestation d'Assurance (auto/habitation), Carte Grise, Carte d'Immatriculation, Permis de Conduire, Contrat Épargne-Vie
        - Assureurs : Wafa Assurance, RMA, Sanlam, AtlantaSanad, AXA Assurance Maroc, MAMDA/MCMA
        - Format RIB : RIB marocain = code pays MA + 26 chiffres (code banque 3, guichet 4, compte 11, clé 2, + autres)
        - Format IBAN Maroc : IBAN = MA + 26 caractères alphanumériques
        
        CHAMPS ESSENTIELS À EXTRAIRE :
        1. Identité du bénéficiaire : Nom et Prénom (PRIORITAIRE)
        2. Numéro CIN/Pièce d'identité du bénéficiaire (format: 7-8 chiffres + 0-2 lettres)
        3. RIB ou IBAN du bénéficiaire (pour virement)
        4. Numéro de contrat d'épargne-vie
        5. Dates de validité : début et fin (format JJ/MM/AAAA)
        6. Montant assuré ou prime
        7. Assureur responsable
        
        CRITÈRES DE VALIDATION :
        1. FORMAT DATES (STRICTEMENT) :
           - Doivent être au format JJ/MM/AAAA
           - Vérifier : Date début < Date fin (cohérence interne)
           - NE PAS COMPARER avec date du jour
        2. INTÉGRITÉ :
           - REJETER si métadonnées suspectes (potential_tampering = True)
           - REJETER si incohérences manifestes
        3. CHAMPS MÉTIER :
           - RIB/IBAN doit être présent et format correct (26+ caractères ou pattern IBAN)
           - Bénéficiaire CIN doit être format MA valide
           - Assureur doit être reconnu ou clairement identifié
        
        Réponds UNIQUEMENT en JSON :
        {{
            "is_valid": bool,
            "score": int (0-100),
            "country": "MAROC",
            "doc_type": "Type de document identifié",
            "dates_extracted": {{
                "start_date": "dd/mm/yyyy",
                "end_date": "dd/mm/yyyy",
                "dates_coherent": bool
            }},
            "extracted_data": {{
                "insurer": "Nom Assureur",
                "policy_number": "Numéro Contrat",
                "beneficiary_name": "Nom Bénéficiaire",
                "beneficiary_cin": "Numéro CIN",
                "beneficiary_rib": "RIB ou IBAN",
                "amount": "Montant assuré ou prime"
            }},
            "format_validation": {{
                "dates_format_valid": bool,
                "rib_format_valid": bool,
                "cin_format_valid": bool
            }},
            "verdict_technique": "VALIDE / INCOMPLET / FORMAT_INVALIDE / FRAUDE / REJET",
            "reason": "Explication en français"
        }}
        
        RÈGLES SCORE :
        - Complet + formats OK + pas fraude : 90-100 (AUTO-ACCEPT)
        - Incomplet ou 1 format KO + pas fraude : 60-89 (HUMAN REVIEW)
        - Fraude détectée : 0-40 (REJETER)
        """
        
        try:
            # Appel Groq avec timeout explicite
            chat = self.client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                timeout=self.groq_timeout,
                response_format={"type": "json_object"}
            )
            result = json.loads(chat.choices[0].message.content)
            
            # Valider et enricher le résultat avec validations strictes
            return self._validate_extracted_data(result)
            
        except groq.AuthenticationError:
            raise ValueError("Clé API GROQ invalide.")
        except Exception as e:
            return {
                "is_valid": False,
                "score": 0,
                "verdict_technique": "ERREUR_SYSTÈME",
                "reason": f"Erreur API/système : {str(e)}"
            }
    
    def _validate_extracted_data(self, groq_result: dict) -> dict:
        """
        Post-traitement : valide les formats extraits par Groq
        et corrige les incohérences.
        """
        format_errors = []
        
        # Valider dates
        dates_ext = groq_result.get("dates_extracted", {})
        start = dates_ext.get("start_date", "")
        end = dates_ext.get("end_date", "")
        
        if start and end:
            is_coh, msg = validate_dates_coherence(start, end)
            if not is_coh:
                format_errors.append(msg)
                groq_result["dates_extracted"]["dates_coherent"] = False
        
        # Valider RIB/IBAN
        extracted = groq_result.get("extracted_data", {})
        rib = extracted.get("beneficiary_rib", "")
        
        if rib:
            is_valid_iban, iban_msg = validate_iban(rib)
            groq_result["format_validation"]["rib_format_valid"] = is_valid_iban
            if not is_valid_iban:
                format_errors.append(iban_msg)
        
        # Valider CIN Maroc
        cin = extracted.get("beneficiary_cin", "")
        if cin:
            is_valid_cin, cin_msg = validate_cin_morocco(cin)
            groq_result["format_validation"]["cin_format_valid"] = is_valid_cin
            if not is_valid_cin:
                format_errors.append(cin_msg)
        
        # Ajuster score basé sur erreurs de format
        original_score = groq_result.get("score", 50)
        score_penalty = len(format_errors) * 5
        final_score = max(0, original_score - score_penalty)
        groq_result["score"] = final_score
        
        # Recalculer verdict basé sur seuil 90
        if final_score >= 90 and not groq_result.get("verdict_technique") == "FRAUDE":
            groq_result["is_valid"] = True
            groq_result["verdict_technique"] = "VALIDE"
        else:
            groq_result["is_valid"] = False
        
        return groq_result