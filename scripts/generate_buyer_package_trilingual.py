"""
Generate Anora Buyer Package in three languages: Nederlands, Francais, English.
Output: D:/download/Anora_Buyer_Package_Trilingual.docx
"""

import sys
import os

# Add scripts dir to path so we can import sibling modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from docx import Document
from gen_bp_helpers import add_language_header, build_section
from gen_bp_nl import NL
from gen_bp_fr import FR
from gen_bp_en import EN


def main():
    doc = Document()

    # --- SECTION 1: NEDERLANDS ---
    add_language_header(doc, "NEDERLANDS")
    build_section(doc, NL)

    # --- SECTION 2: FRANCAIS ---
    add_language_header(doc, "FRAN\u00c7AIS")
    build_section(doc, FR)

    # --- SECTION 3: ENGLISH ---
    add_language_header(doc, "ENGLISH")
    build_section(doc, EN)

    # Save
    output_path = r"D:\download\Anora_Buyer_Package_Trilingual.docx"
    doc.save(output_path)
    print(f"Trilingual buyer package saved to: {output_path}")


if __name__ == "__main__":
    main()
