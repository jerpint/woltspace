// The tabs and pages: the file to change first. Pages are made of the parts in kit.tsx.
import { IonApp, IonIcon, IonLabel, IonRouterOutlet, IonTabBar, IonTabButton, IonTabs } from "@ionic/react";
import { IonReactRouter } from "@ionic/react-router";
import { createOutline, listOutline } from "ionicons/icons";
import { Navigate, Route, useParams } from "react-router-dom";
import { type Data, type Item, useData } from "./data";
import { Field, Page, Row, Section, Sections, Text } from "./kit";

const TABS = [
  { path: "/list", name: "List", icon: listOutline },
  { path: "/answers", name: "Answers", icon: createOutline },
];

export const App = () => (
  <IonApp>
    <IonReactRouter>
      <IonTabs>
        <IonRouterOutlet>
          <Route path="/list" element={<List />} />
          <Route path="/answers" element={<Answers />} />
          <Route path="/list/:id" element={<One back="/list" />} />
          <Route path="/answers/:id" element={<One back="/answers" />} />
          <Route path="*" element={<Navigate to="/list" replace />} />
        </IonRouterOutlet>
        <IonTabBar slot="bottom">
          {TABS.map((t) => (
            <IonTabButton key={t.path} tab={t.path.slice(1)} href={t.path}>
              <IonIcon icon={t.icon} aria-hidden="true" />
              <IonLabel>{t.name}</IonLabel>
            </IonTabButton>
          ))}
        </IonTabBar>
      </IonTabs>
    </IonReactRouter>
  </IonApp>
);

const items = (d: Data) => d.sections.flatMap((s) => s.items);
const state = (i: Item, d: Data) => (!i.ask ? "To read" : d.saved[i.id]?.trim() ? "Answered" : "Not answered");

const List = () => (
  <Page title="List">
    {(d) => (
      <>
        <h1>{d.title}</h1>
        <Sections>
          {d.sections.map((s) => (
            <Section key={s.name} name={s.name} count={`${s.items.length} to read`}>
              {s.items.map((i) => (
                <Row key={i.id} to={`/list/${i.id}`} title={i.title} state={state(i, d)} />
              ))}
            </Section>
          ))}
        </Sections>
      </>
    )}
  </Page>
);

const Answers = () => (
  <Page title="Answers">
    {(d) => {
      const done = items(d).filter((i) => d.saved[i.id]?.trim());
      if (!done.length) return <p data-wolt="">Nothing answered yet. Open something in the list and answer its question.</p>;
      return done.map((i) => <Row key={i.id} to={`/answers/${i.id}`} title={i.title} state={state(i, d)} />);
    }}
  </Page>
);

function One({ back }: { back: string }) {
  const { id } = useParams();
  const { data } = useData();
  const name = data && items(data).find((x) => x.id === id)?.title;
  return (
    <Page title={name ?? "Item"} back={back}>
      {(d) => {
        const i = items(d).find((x) => x.id === id);
        if (!i) return <p data-wolt="">This page is not here any more.</p>;
        return (
          <>
            <h1>{i.title}</h1>
            {i.text.map((t) => (
              <Text key={t}>{t}</Text>
            ))}
            {i.ask && <Field id={i.id} label={i.ask} />}
          </>
        );
      }}
    </Page>
  );
}
