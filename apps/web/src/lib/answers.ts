import { formText } from "./form";

/** Reads the answers form: null body when a question has neither an answer nor "Not sure". */
export function answersBody(questionIds: string[], formData: FormData) {
  const values = Object.fromEntries(questionIds.map((id) => [id, formText(formData.get(`answer-${id}`))]));
  const notSure = questionIds.filter((id) => formData.get(`not-sure-${id}`) === "on");
  const complete = questionIds.every((id) => values[id] || notSure.includes(id));
  const body = complete
    ? { answers: questionIds.map((id) => ({ question_id: id, answer: notSure.includes(id) ? null : (values[id] ?? "") })) }
    : null;
  return { body, values, notSure };
}
