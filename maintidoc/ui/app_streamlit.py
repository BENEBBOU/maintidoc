"""Interface de démonstration Streamlit (passe par l'API FastAPI).

Lancement :  uv run streamlit run maintidoc/ui/app_streamlit.py
"""
import os

import pymupdf
import requests
import streamlit as st

API = os.getenv("MAINTIDOC_API_URL", "http://localhost:8000")
COMPTES = {"Opérateur (public)": "demo-operateur", "Technicien": "demo-technicien",
           "Expert maintenance": "demo-expert", "Administrateur": "demo-admin"}

st.set_page_config(page_title="MaintiDoc", page_icon="🛠️", layout="wide")


def appel(methode, chemin, **kw):
    r = requests.request(methode, f"{API}{chemin}", headers={"X-API-Key": st.session_state.cle}, timeout=600, **kw)
    if r.status_code >= 400:
        st.error(f"Erreur {r.status_code} : {r.json().get('detail', r.text) if r.headers.get('content-type', '').startswith('application/json') else r.text}")
        return None
    return r


@st.cache_data(show_spinner=False, ttl=600)
def image_page(doc_id, version, page, cle):
    r = requests.get(f"{API}/documents/{doc_id}/{version}/pdf", headers={"X-API-Key": cle}, timeout=60)
    if r.status_code != 200:
        return None, None
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        return doc[page - 1].get_pixmap(dpi=90).tobytes("png"), r.content


# ---------------------------------------------------------------- barre latérale
with st.sidebar:
    st.title("🛠️ MaintiDoc")
    st.caption("Assistant documentaire pour techniciens de maintenance - étape 1")
    profil = st.selectbox("Profil (compte de démonstration)", list(COMPTES), index=1)
    st.session_state.cle = COMPTES[profil]
    try:
        sante = requests.get(f"{API}/health", timeout=5).json()
        st.success(f"API connectée - {sante['index'].get('points', 0)} passages indexés")
        st.caption(f"LLM : {sante['llm']}")
    except Exception:
        st.error(f"API injoignable sur {API}. Lancez : uv run uvicorn maintidoc.api.main:app --port 8000")
        st.stop()
    moi = appel("GET", "/moi").json()
    st.write(f"**Rôle :** {moi['role']}  \n**Niveaux consultables :** {', '.join(moi['niveaux_autorises'])}")
    st.divider()
    famille = st.selectbox("Famille d'équipements", ["toutes", "compresseur", "pompe"])
    modele = st.text_input("Modèle (optionnel)", placeholder="ex. PC-80")
    k = st.slider("Nombre de passages", 1, 10, 5)
    st.caption("⚠️ MaintiDoc ne pilote aucun équipement et ne remplace pas un technicien qualifié.")

onglet_qr, onglet_docs, onglet_ajout = st.tabs(["💬 Questions", "📚 Documents accessibles", "➕ Ajouter un PDF"])

# ---------------------------------------------------------------- questions
with onglet_qr:
    exemples = ["Quel est l'intervalle de graissage des roulements de la pompe PC-80 ?",
                "Que signifie le code défaut A07 sur le compresseur CV-22 et que faire ?",
                "Comment remplacer la garniture mécanique de la PC-50 ?",
                "Quel couple de serrage pour le bouchon de vidange du CV-37 ?"]
    choix = st.selectbox("Exemples", ["(saisie libre)"] + exemples)
    question = st.text_area("Votre question technique", value="" if choix == "(saisie libre)" else choix, height=80)
    if st.button("Poser la question", type="primary", disabled=len(question.strip()) < 3):
        corps = {"question": question, "k": k, "famille": None if famille == "toutes" else famille,
                 "modele": modele.strip() or None}
        with st.spinner("Recherche des passages et génération de la réponse..."):
            r = appel("POST", "/ask", json=corps)
        if r is not None:
            st.session_state.derniere = r.json()

    rep = st.session_state.get("derniere")
    if rep:
        badge = "✅ Réponse fondée sur des sources citées" if rep["fondee"] else "⚠️ Réponse sans citation valide"
        st.markdown(f"#### Réponse  \n{badge} - mode `{rep['mode']}` - {rep['duree_s']} s")
        st.markdown(rep["reponse"])
        if rep.get("faits_non_verifies"):
            st.error("Valeurs non retrouvées dans leur contexte au sein des sources - à vérifier sur le document "
                     "avant toute intervention : " + ", ".join(rep["faits_non_verifies"]))
        if rep.get("citations_automatiques"):
            st.caption("ℹ️ Certaines citations ont été rattachées automatiquement aux sources par la vérification.")
        if rep["citations_invalides"]:
            st.warning(f"Citations ne correspondant à aucune source : {', '.join(rep['citations_invalides'])}")
        if rep["sources"]:
            st.markdown("#### Références")
            for s in rep["sources"]:
                titre = f"{'📌' if s['citee'] else '▫️'} [{s['ref']}] {s['reference']} - score {s['score']:.3f} - accès {s['niveau_acces']}"
                with st.expander(titre):
                    col1, col2 = st.columns([3, 2])
                    col1.caption(s["titre"])
                    col1.text(s["extrait"])
                    png, pdf = image_page(s["doc_id"], s["version"], s["page"], st.session_state.cle)
                    if png:
                        col2.image(png, caption=f"{s['doc_id']} v{s['version']} - page {s['page']}")
                        col2.download_button("Télécharger le PDF", pdf, file_name=s["fichier"],
                                             key=f"dl-{s['ref']}-{s['doc_id']}")

# ---------------------------------------------------------------- documents
with onglet_docs:
    r = appel("GET", "/documents")
    if r is not None:
        docs = r.json()
        st.write(f"{len(docs)} documents accessibles avec le profil **{moi['role']}**")
        st.dataframe(docs, use_container_width=True, hide_index=True)

# ---------------------------------------------------------------- ajout
with onglet_ajout:
    if not moi["peut_ingerer"]:
        st.info("Seul le profil Administrateur peut ajouter des documents.")
    else:
        with st.form("ajout"):
            fichier = st.file_uploader("Fichier PDF", type=["pdf"])
            c1, c2, c3 = st.columns(3)
            doc_id = c1.text_input("Identifiant", placeholder="MAN-XYZ")
            version = c2.text_input("Version", value="1.0")
            niveau = c3.selectbox("Niveau d'accès", ["public", "technicien", "expert"], index=1)
            titre = st.text_input("Titre")
            c4, c5, c6 = st.columns(3)
            fam = c4.selectbox("Famille", ["compresseur", "pompe", "general"])
            mod = c5.text_input("Modèle", value="tous")
            typ = c6.selectbox("Type", ["manuel", "procedure", "depannage", "bulletin_technique", "guide", "autre"])
            if st.form_submit_button("Indexer le document") and fichier and doc_id and titre:
                with st.spinner("Extraction, découpage, embeddings et indexation..."):
                    r = appel("POST", "/documents", files={"fichier": (fichier.name, fichier.getvalue(), "application/pdf")},
                              data=dict(doc_id=doc_id, titre=titre, version=version, famille=fam, modele=mod,
                                        type_doc=typ, niveau_acces=niveau))
                if r is not None:
                    st.success(f"Document indexé : {r.json()}")
