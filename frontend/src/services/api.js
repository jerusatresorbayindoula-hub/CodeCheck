const API_URL = 'http://localhost:8000/api'

export async function soumettreTP(donnees) {
  const reponse = await fetch(`${API_URL}/submissions`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify(donnees)
  })

  const resultat = await reponse.json()

  if (!reponse.ok) {
    throw new Error(
      resultat.detail || 'Erreur lors de la soumission du TP.'
    )
  }

  return resultat
}