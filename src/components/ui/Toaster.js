import React from 'react';
import './Toaster.css';

const Ctx = React.createContext(null);

export function Toaster(){
  const ctx = React.useContext(Ctx);
  return (
    <div className="toasts">
      {ctx?.items?.map((t)=>(
        <div key={t.id} className={`toast ${t.kind}`}>
          <span className="msg">{t.text}</span>
        </div>
      ))}
    </div>
  );
}

export function ToastProvider({ children }){
  const [items, setItems] = React.useState([]);

  const api = React.useMemo(()=>({
    push(text, kind='info'){
      const id = Math.random().toString(36).slice(2);
      setItems((arr)=>[...arr, { id, text, kind }]);
      setTimeout(()=>{ setItems((arr)=>arr.filter(x=>x.id!==id)); }, 5000);
    },
    items
  }), [items]);

  return <Ctx.Provider value={api}>{children}</Ctx.Provider>;
}

export function useToasts(){
  const ctx = React.useContext(Ctx);
  if (!ctx) {
    return { push: ()=>{} };
  }
  return { push: ctx.push };
}
