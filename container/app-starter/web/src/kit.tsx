// The parts pages are made of. Each one carries a data-wolt label, so the wolt button knows what is on screen
// without any work in the pages. A new part needs one too: say what it is and what state it is in.
import {
  IonAccordion,
  IonAccordionGroup,
  IonBackButton,
  IonButton,
  IonButtons,
  IonContent,
  IonHeader,
  IonItem,
  IonLabel,
  IonList,
  IonPage,
  IonTitle,
  IonToolbar,
} from "@ionic/react";
import { type ReactNode, useId } from "react";
import { type Data, load, save, useData } from "./data";

/** A page: its bar, and the content once it is there. `back` is where the back button goes. */
export function Page({ title, back, children }: { title: string; back?: string; children: (d: Data) => ReactNode }) {
  const { data, failed } = useData();
  return (
    <IonPage data-page={title}>
      <IonHeader>
        <IonToolbar>
          {back && (
            <IonButtons slot="start">
              <IonBackButton defaultHref={back} />
            </IonButtons>
          )}
          <IonTitle>{title}</IonTitle>
        </IonToolbar>
      </IonHeader>
      <IonContent>
        <main className="wrap">
          {data ? (
            children(data)
          ) : failed ? (
            <div role="alert" data-wolt="The app could not load its content.">
              <p>Can’t load this right now. Check your connection, or reload the page to sign in again.</p>
              <IonButton onClick={load}>Try again</IonButton>
            </div>
          ) : (
            <p role="status">Loading</p>
          )}
        </main>
      </IonContent>
    </IonPage>
  );
}

/** Sections that open and close. Their rows are on screen, and so in the note, only while they are open. */
export const Sections = ({ children }: { children: ReactNode }) => (
  <IonAccordionGroup multiple>{children}</IonAccordionGroup>
);
export const Section = ({ name, count, children }: { name: string; count: string; children: ReactNode }) => (
  <IonAccordion value={name}>
    <IonItem slot="header" data-wolt={`Section: ${name} (${count})`}>
      <IonLabel>
        <strong>{name}</strong>
        <p>{count}</p>
      </IonLabel>
    </IonItem>
    <IonList slot="content">{children}</IonList>
  </IonAccordion>
);

/** One line in a list, with where it leads and what state it is in. */
export const Row = ({ to, title, state }: { to: string; title: string; state: string }) => (
  <IonItem routerLink={to} detail data-wolt={`- ${title} (${state})`}>
    <IonLabel className="ion-text-wrap">
      {title}
      <p>{state}</p>
    </IonLabel>
  </IonItem>
);

/** A paragraph the wolt should know is being read. */
export const Text = ({ children }: { children: string }) => <p data-wolt={`Reading: ${children}`}>{children}</p>;

/** A question with a field that saves by itself. */
export function Field({ id, label }: { id: string; label: string }) {
  const { data, saves } = useData();
  const field = useId();
  const text = data?.saved[id] ?? "";
  return (
    <section
      data-wolt={`Question: ${label}\n${text.trim() ? `My answer so far: ${text.trim()}` : "Not answered yet."}`}
    >
      <label htmlFor={field}>{label}</label>
      <textarea id={field} value={text} maxLength={20000} onChange={(e) => save(id, e.target.value)} />
      <p className="quiet" role="status">
        {saves[id] ?? ""}
      </p>
    </section>
  );
}
