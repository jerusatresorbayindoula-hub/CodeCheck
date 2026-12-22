import { createSubmission } from '../api/client'

export async function soumettreTP(donnees) {
  return await createSubmission(donnees)
}
