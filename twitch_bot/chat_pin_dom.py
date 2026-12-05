"""Read-only ID matching scoped to visible chat components, never cookies or app-wide state."""
CHAT_ROWS = '[data-a-target="chat-line-message"], .chat-line__message'
PINNED = ('[data-a-target="pinned-chat-message"], [data-a-target="pinned-message"], '
          '[data-test-selector="pinned-message"], [data-test-selector="pinned-chat-message"], '
          '[data-a-target="pinned-message-container"], .pinned-chat-message, '
          '[role="region"][aria-label="Pinned message"], '
          '[role="region"][aria-label="Закреплённое сообщение"]')

# Only known message ID fields are examined. An explicit different message ID
# is a conflict, not an invitation to search unrelated parent components.
MATCH_FUNCTION = r'''
function matchMessage(root, expected) {
  function domId(node) {
    for (const name of ['data-id','data-message-id']) {
      const value=node.getAttribute(name);
      if(value) return value===expected ? 1 : -1;
    }
    return 0;
  }
  function propsId(props) {
    if(!props || typeof props!=='object') return 0;
    const values=[props.message?.message?.id,props.message?.id,
      props.message?.messageId,props.message?.message_id,props.messageId,props.message_id];
    if(values.some(value=>value===expected)) return 1;
    if(values.some(value=>typeof value==='string'&&value)) return -1;
    return props.id===expected ? 1 : 0;
  }
  function own(node) {
    const direct=domId(node);if(direct) return direct;
    const keys=Object.keys(node);
    for(const key of keys.filter(key=>key.startsWith('__reactProps$'))) {
      const result=propsId(node[key]);if(result) return result;
    }
    for(const key of keys.filter(key=>key.startsWith('__reactFiber$')||key.startsWith('__reactInternalInstance$'))) {
      let fiber=node[key];
      for(let depth=0;fiber&&depth<8;depth++,fiber=fiber.return) {
        if(fiber.stateNode instanceof Element && !root.contains(fiber.stateNode)) break;
        const result=propsId(fiber.memoizedProps);if(result) return result;
        if(fiber.key===expected || fiber.key==='message-'+expected) return 1;
      }
    }
    return 0;
  }
  const result=own(root);if(result) return result===1;
  const nodes=Array.from(root.querySelectorAll('[data-id],[data-message-id],[data-a-target="chat-line-message"],.chat-line__message'));
  const outer=nodes.filter(node=>!nodes.some(parent=>parent!==node&&parent.contains(node)));
  for(const node of outer.slice(0,100)) {const found=own(node);if(found) return found===1;}
  return false;
}
'''
MATCH_ID = '(root, expected)=>{'+MATCH_FUNCTION+'return matchMessage(root,expected);}'
FIND_ROWS = '({rows,pinned,id})=>{'+MATCH_FUNCTION+r'''
 const candidates=Array.from(document.querySelectorAll(rows)).filter(node=>!node.closest(pinned));
 const outer=candidates.filter(node=>!candidates.some(parent=>parent!==node&&parent.contains(node)));
 let count=0;
 for(const node of outer.slice(-300)) {
   if(matchMessage(node,id)) {node.setAttribute('data-bot-pin-id',id);count++;}
 }
 return count;
}'''
