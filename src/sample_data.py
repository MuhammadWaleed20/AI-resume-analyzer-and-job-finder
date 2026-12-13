"""Fake sample CVs across multiple fields for instant demo without uploading personal data."""

from __future__ import annotations

SAMPLE_CVS: dict[str, dict[str, str]] = {
    "ai_student": {
        "label": "BS AI Student (NLP & Python)",
        "filename": "sample_ai_student_cv.txt",
        "text": (
            "SARA AHMED\n"
            "Islamabad, Pakistan | sara.sample@example.com | +92-300-0000000\n\n"
            "SUMMARY\n"
            "Final-year BS Artificial Intelligence student focused on NLP, LLMs, and backend engineering in Python and C++.\n\n"
            "EDUCATION\n"
            "BS Artificial Intelligence — National University (2023 - 2027), CGPA: 3.7/4.0\n\n"
            "EXPERIENCE\n"
            "AI Engineering Intern — SampleTech Labs (Jun 2026 - Sep 2026)\n"
            "- Built a Retrieval-Augmented Generation (RAG) FAQ assistant with FastAPI and Python, cutting lookup time by 40%.\n"
            "- Evaluated prompt variants across 120 test queries using precision and NDCG metrics.\n\n"
            "PROJECTS\n"
            "- Urdu-English Sentiment Classifier: Fine-tuned transformer model in PyTorch achieving 88% F1 score.\n"
            "- High-Speed Inverted Index: Implemented BM25 document retrieval in C++.\n\n"
            "SKILLS\n"
            "Python, C++, PyTorch, NLP, LLMs, RAG, FastAPI, SQL, Git, Docker"
        ),
    },
    "accountant": {
        "label": "Financial Accountant (Non-Tech)",
        "filename": "sample_accountant_cv.txt",
        "text": (
            "AMINA TARIQ\n"
            "Lahore, Pakistan | amina.sample@example.com | +92-300-0000001\n\n"
            "SUMMARY\n"
            "Detail-oriented Financial Accountant with 2 years of experience in IFRS reporting, monthly reconciliations, and statutory audit support.\n\n"
            "EDUCATION\n"
            "BS Accounting & Finance — Punjab University (2020 - 2024)\n\n"
            "EXPERIENCE\n"
            "Junior Accountant — Horizon Traders Pvt Ltd (Jul 2024 - Present)\n"
            "- Prepared monthly P&L, balance sheets, and bank reconciliations for 45+ vendor accounts in QuickBooks and Excel.\n"
            "- Assisted external auditors with IFRS compliance documentation and quarterly tax filings.\n\n"
            "SKILLS\n"
            "IFRS, Financial Modeling, Excel, QuickBooks, Taxation, Accounts Payable, Accounts Receivable, Audit Support"
        ),
    },
    "marketer": {
        "label": "Digital Marketer (Non-Tech)",
        "filename": "sample_marketer_cv.txt",
        "text": (
            "BILAL HASSAN\n"
            "Karachi, Pakistan | bilal.sample@example.com | +92-300-0000002\n\n"
            "SUMMARY\n"
            "Digital Marketing Specialist with 1.5 years of experience growing organic traffic through SEO and managing Meta Ads campaigns.\n\n"
            "EXPERIENCE\n"
            "Digital Marketing Executive — Crescent Retail (Jan 2025 - Present)\n"
            "- Increased organic search visits by 55% in 6 months via on-page SEO and content strategy.\n"
            "- Managed PKR 400k/month Meta Ads budget with 3.4x ROAS tracked in Google Analytics (GA4).\n\n"
            "SKILLS\n"
            "SEO, Google Analytics, Meta Ads, Content Strategy, Copywriting, Email Marketing, Canva"
        ),
    },
}
