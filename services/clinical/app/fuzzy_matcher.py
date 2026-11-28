"""
Clinical Service — Fuzzy Matching

Fuzzy string matching for clinical entity resolution using multiple algorithms.
"""

from typing import Dict, List, Tuple, Any, Optional
import re
from difflib import SequenceMatcher
from dataclasses import dataclass

# Try to import fuzzywuzzy (RapidFuzz), fall back to basic matching
try:
    from rapidfuzz import fuzz, process
    HAVE_RAPIDFUZZ = True
except ImportError:
    HAVE_RAPIDFUZZ = False


@dataclass
class MatchResult:
    """Result of a fuzzy match operation."""
    similarity_score: float  # 0.0 to 1.0
    match_method: str
    match_reason: str
    matched_fields: List[str]


class FuzzyMatcher:
    """
    Fuzzy matching for clinical entities.
    
    Uses multiple algorithms:
    - Exact matching (codes, normalized text)
    - Levenshtein distance (character-level similarity)
    - Token-based matching (word-level similarity)
    - Phonetic matching (for names)
    """
    
    def __init__(self, threshold: float = 0.85):
        """
        Initialize fuzzy matcher.
        
        Args:
            threshold: Minimum similarity score for a match (0.0 to 1.0)
        """
        self.threshold = threshold
    
    def normalize_text(self, text: str) -> str:
        """
        Normalize text for comparison.
        
        - Lowercase
        - Remove punctuation
        - Remove extra whitespace
        - Remove common medical prefixes/suffixes
        """
        if not text:
            return ""
        
        # Lowercase
        text = text.lower()
        
        # Replace hyphens and other punctuation with space
        text = re.sub(r'[^\w\s]', ' ', text)
        
        # Remove extra whitespace
        text = ' '.join(text.split())

        
        # Remove common medical terms that don't add meaning
        stopwords = ['disorder', 'disease', 'syndrome', 'condition']
        words = text.split()
        words = [w for w in words if w not in stopwords]
        
        return ' '.join(words)
    
    def exact_match(self, str1: str, str2: str) -> bool:
        """Check if two strings match exactly after normalization."""
        return self.normalize_text(str1) == self.normalize_text(str2)
    
    def levenshtein_similarity(self, str1: str, str2: str) -> float:
        """
        Calculate Levenshtein similarity (character-level).
        
        Returns:
            Similarity score from 0.0 (no match) to 1.0 (exact match)
        """
        if not str1 or not str2:
            return 0.0
        
        if HAVE_RAPIDFUZZ:
            return fuzz.ratio(str1.lower(), str2.lower()) / 100.0
        else:
            # Fallback to SequenceMatcher
            return SequenceMatcher(None, str1.lower(), str2.lower()).ratio()
    
    def token_similarity(self, str1: str, str2: str) -> float:
        """
        Calculate token-based similarity (word-level).
        
        Better for phrases where word order may differ.
        """
        if not str1 or not str2:
            return 0.0
        
        if HAVE_RAPIDFUZZ:
            return fuzz.token_sort_ratio(str1.lower(), str2.lower()) / 100.0
        else:
            # Fallback: simple token overlap
            tokens1 = set(str1.lower().split())
            tokens2 = set(str2.lower().split())
            if not tokens1 or not tokens2:
                return 0.0
            intersection = tokens1 & tokens2
            union = tokens1 | tokens2
            return len(intersection) / len(union)
    
    def partial_similarity(self, str1: str, str2: str) -> float:
        """
        Calculate partial similarity.
        
        Useful when one string is a substring of another.
        E.g., "diabetes" matches "diabetes mellitus type 2"
        """
        if not str1 or not str2:
            return 0.0
        
        if HAVE_RAPIDFUZZ:
            return fuzz.partial_ratio(str1.lower(), str2.lower()) / 100.0
        else:
            # Check if one is substring of other
            s1 = str1.lower()
            s2 = str2.lower()
            if s1 in s2 or s2 in s1:
                return 0.8  # High score for substring match
            return self.levenshtein_similarity(str1, str2)
    
    def code_similarity(self, code1: Optional[str], code2: Optional[str],
                       system1: Optional[str], system2: Optional[str]) -> Tuple[float, str]:
        """
        Compare medical codes (ICD-10, SNOMED, LOINC, etc.).
        
        Returns:
            (similarity_score, match_reason)
        """
        # Both codes must exist
        if not code1 or not code2:
            return 0.0, "no_code"
        
        # Normalize codes (remove dots, hyphens)
        code1_norm = re.sub(r'[.-]', '', code1.upper())
        code2_norm = re.sub(r'[.-]', '', code2.upper())
        
        # Exact code match
        if code1_norm == code2_norm:
            # If systems also match, perfect
            if system1 and system2 and system1 == system2:
                return 1.0, "exact_code_and_system"
            return 0.95, "exact_code_different_system"
        
        # Hierarchical code matching (e.g., ICD-10 parent codes)
        # E.g., E11.9 (diabetes) matches E11 (diabetes category)
        if code1_norm.startswith(code2_norm) or code2_norm.startswith(code1_norm):
            return 0.85, "hierarchical_code_match"
        
        return 0.0, "code_mismatch"
    
    def match_entities(self, entity1: Dict[str, Any], entity2: Dict[str, Any]) -> MatchResult:
        """
        Match two clinical entities.
        
        Considers:
        - Standard codes (ICD-10, SNOMED, etc.)
        - Display names
        - Additional attributes
        
        Returns:
            MatchResult with similarity score and details
        """
        scores = []
        matched_fields = []
        match_reasons = []
        
        # 1. Code matching (highest priority)
        code1 = entity1.get("standard_code")
        code2 = entity2.get("standard_code")
        system1 = entity1.get("standard_system")
        system2 = entity2.get("standard_system")
        
        if code1 and code2:
            code_score, code_reason = self.code_similarity(code1, code2, system1, system2)
            if code_score > 0:
                scores.append(("code", code_score, 2.0))  # Weight: 2x
                matched_fields.append("code")
                match_reasons.append(code_reason)
        
        # 2. Display name matching
        name1 = entity1.get("display_name", "")
        name2 = entity2.get("display_name", "")
        
        if name1 and name2:
            # Try multiple methods
            exact = self.exact_match(name1, name2)
            if exact:
                scores.append(("display_name", 1.0, 1.5))  # Weight: 1.5x
                matched_fields.append("display_name_exact")
                match_reasons.append("exact_name_match")
            else:
                # Token-based (best for medical terms)
                token_score = self.token_similarity(name1, name2)
                if token_score >= self.threshold * 0.8:  # Lower threshold for tokens
                    scores.append(("display_name_token", token_score, 1.5))
                    matched_fields.append("display_name_token")
                    match_reasons.append("token_similarity")
                
                # Character-based (backup)
                char_score = self.levenshtein_similarity(name1, name2)
                if char_score >= self.threshold * 0.8:
                    scores.append(("display_name_char", char_score, 1.0))
                    matched_fields.append("display_name_char")
                    match_reasons.append("character_similarity")
                
                # Partial match (for abbreviations)
                partial_score = self.partial_similarity(name1, name2)
                if partial_score >= 0.85:
                    scores.append(("display_name_partial", partial_score, 1.2))
                    matched_fields.append("display_name_partial")
                    match_reasons.append("partial_match")
        
        # 3. Normalized data matching (entity-specific fields)
        norm1 = entity1.get("normalized_data", {})
        norm2 = entity2.get("normalized_data", {})
        
        # Common fields to compare
        comparable_fields = ["dosage", "frequency", "route", "body_site", "severity", "status"]
        for field in comparable_fields:
            val1 = norm1.get(field)
            val2 = norm2.get(field)
            if val1 and val2:
                if str(val1).lower() == str(val2).lower():
                    scores.append((f"normalized_{field}", 1.0, 0.5))
                    matched_fields.append(field)
        
        # Calculate weighted average
        if not scores:
            return MatchResult(
                similarity_score=0.0,
                match_method="no_match",
                match_reason="no_comparable_fields",
                matched_fields=[]
            )
        
        total_weight = sum(weight for _, _, weight in scores)
        weighted_sum = sum(score * weight for _, score, weight in scores)
        final_score = weighted_sum / total_weight
        
        # Determine match method
        if any("code" in field for field, _, _ in scores):
            match_method = "code_based"
        elif any("token" in field for field, _, _ in scores):
            match_method = "fuzzy_token"
        else:
            match_method = "fuzzy_char"
        
        return MatchResult(
            similarity_score=final_score,
            match_method=match_method,
            match_reason=" + ".join(match_reasons),
            matched_fields=matched_fields
        )
    
    def find_best_match(self, query_entity: Dict[str, Any],
                       candidates: List[Dict[str, Any]]) -> Optional[Tuple[int, MatchResult]]:
        """
        Find best match for a query entity from a list of candidates.
        
        Returns:
            (candidate_index, MatchResult) or None if no match above threshold
        """
        best_idx = None
        best_result = None
        
        for idx, candidate in enumerate(candidates):
            result = self.match_entities(query_entity, candidate)
            if result.similarity_score >= self.threshold:
                if best_result is None or result.similarity_score > best_result.similarity_score:
                    best_idx = idx
                    best_result = result
        
        if best_idx is not None:
            return best_idx, best_result
        return None
    
    def detect_duplicates(self, entities: List[Dict[str, Any]],
                         duplicate_threshold: float = 0.90) -> List[Tuple[int, int, MatchResult]]:
        """
        Detect duplicate entities in a list.
        
        Returns:
            List of (index1, index2, MatchResult) for potential duplicates
        """
        duplicates = []
        n = len(entities)
        
        for i in range(n):
            for j in range(i + 1, n):
                result = self.match_entities(entities[i], entities[j])
                if result.similarity_score >= duplicate_threshold:
                    duplicates.append((i, j, result))
        
        return duplicates
