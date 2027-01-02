// Remplace les bulles d'erreur du navigateur par un message sous la case, au style du site.
function message(champ) {
  const etat = champ.validity;
  if (etat.valueMissing) return champ.type === "file" ? "Choisissez au moins un fichier." : "Remplissez cette case.";
  if (etat.typeMismatch) return "Écrivez une adresse complète, par exemple nom@exemple.com.";
  if (etat.tooShort) {
    const reste = champ.minLength - champ.value.length;
    return `Encore ${reste} caractère${reste > 1 ? "s" : ""} : il en faut ${champ.minLength} au minimum.`;
  }
  return champ.validationMessage;
}

function effacer(champ) {
  document.getElementById("alerte-" + champ.name)?.remove();
  champ.removeAttribute("aria-invalid");
  champ.removeAttribute("aria-describedby");
}

document.addEventListener("invalid", (evenement) => {
  evenement.preventDefault();   // pas de bulle du navigateur
  const champ = evenement.target;
  effacer(champ);
  const alerte = document.createElement("span");
  alerte.id = "alerte-" + champ.name;
  alerte.className = "alerte";
  alerte.setAttribute("role", "alert");
  alerte.textContent = message(champ);
  (champ.closest(".secret, .depot") || champ).after(alerte);
  champ.setAttribute("aria-invalid", "true");
  champ.setAttribute("aria-describedby", alerte.id);
  champ.form.querySelector("[aria-invalid]").focus();
}, true);

document.addEventListener("input", (evenement) => {
  if (evenement.target.hasAttribute("aria-invalid")) effacer(evenement.target);
});

// Relevés choisis : leurs noms remplacent « Choisir vos relevés ».
const depot = document.querySelector(".depot input");
depot?.addEventListener("change", () => {
  const noms = [...depot.files].map((fichier) => fichier.name);
  const titre = depot.parentElement.querySelector("b"), detail = depot.parentElement.querySelector("small");
  titre.textContent = !noms.length ? "Choisir vos relevés"
    : noms.length === 1 ? "1 relevé choisi" : `${noms.length} relevés choisis`;
  detail.textContent = noms.join(", ") || "ou glissez-les ici";
});

// Suggestions de commerces. Sans JavaScript, la liste du navigateur (datalist) reste disponible.
const recherche = document.querySelector(".suggestions input");
if (recherche) {
  const noms = [...document.getElementById("commerces").options].map((option) => option.value);
  const simple = (texte) => texte.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const liste = document.createElement("ul");
  let actif = -1;
  liste.id = "liste-commerces";
  liste.setAttribute("role", "listbox");
  liste.setAttribute("aria-label", "Commerces");
  liste.hidden = true;
  recherche.removeAttribute("list");
  recherche.setAttribute("role", "combobox");
  recherche.setAttribute("aria-controls", liste.id);
  recherche.setAttribute("aria-expanded", "false");
  recherche.after(liste);

  const fermer = () => {
    liste.hidden = true;
    actif = -1;
    recherche.setAttribute("aria-expanded", "false");
    recherche.removeAttribute("aria-activedescendant");
  };
  const choisir = (nom) => { recherche.value = nom; fermer(); recherche.form.requestSubmit(); };
  const ouvrir = () => {
    const trouves = noms.filter((nom) => simple(nom).includes(simple(recherche.value.trim())));
    liste.replaceChildren(...trouves.map((nom, rang) => {
      const ligne = document.createElement("li");
      ligne.id = "commerce-" + rang;
      ligne.setAttribute("role", "option");
      ligne.textContent = nom;
      // mousedown : avant que la case perde le focus et ferme la liste.
      ligne.addEventListener("mousedown", (evenement) => { evenement.preventDefault(); choisir(nom); });
      return ligne;
    }));
    fermer();
    liste.hidden = !trouves.length;
    recherche.setAttribute("aria-expanded", String(!liste.hidden));
  };
  const surligner = (rang) => {
    liste.children[actif]?.removeAttribute("aria-selected");
    actif = (rang + liste.children.length) % liste.children.length;
    const ligne = liste.children[actif];
    ligne.setAttribute("aria-selected", "true");
    ligne.scrollIntoView({ block: "nearest" });
    recherche.setAttribute("aria-activedescendant", ligne.id);
  };

  recherche.addEventListener("click", ouvrir);
  recherche.addEventListener("input", ouvrir);
  recherche.addEventListener("blur", fermer);
  recherche.addEventListener("keydown", (evenement) => {
    if (evenement.key === "ArrowDown" || evenement.key === "ArrowUp") {
      evenement.preventDefault();
      if (liste.hidden) ouvrir();
      if (!liste.hidden) surligner(evenement.key === "ArrowDown" ? actif + 1 : Math.max(actif, 0) - 1);
    } else if (evenement.key === "Enter" && actif >= 0) {
      evenement.preventDefault();
      choisir(liste.children[actif].textContent);
    } else if (evenement.key === "Escape" && !liste.hidden) {
      evenement.preventDefault();
      fermer();
    }
  });
}
