# LangGraph 그래프

`create_bid_review_graph().get_graph().draw_mermaid()`로 만든 그림이다(`python scripts/draw_langgraph.py`로 다시 만든다). 실선은 고정 Edge, 점선은 조건부 Edge다.

<!-- langgraph-graph:start -->
```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	t1_extract(t1_extract)
	g2b_notice_lookup(g2b_notice_lookup)
	t15_verify(t15_verify)
	t15_route(t15_route)
	targeted_retrieval(targeted_retrieval)
	t15_reverify(t15_reverify)
	t1_reanalyze(t1_reanalyze)
	t2_company_rag_retrieval(t2_company_rag_retrieval)
	t2_company_match(t2_company_match)
	t3_similar_projects(t3_similar_projects)
	t23_evaluate(t23_evaluate)
	t4_report(t4_report)
	t4_validate(t4_validate)
	t4_route(t4_route)
	final_review(final_review)
	human_review(human_review)
	__end__([<p>__end__</p>]):::last
	__start__ --> t1_extract;
	g2b_notice_lookup --> t15_verify;
	human_review -. &nbsp;end&nbsp; .-> __end__;
	human_review -. &nbsp;reverify&nbsp; .-> t15_verify;
	human_review -. &nbsp;company_match&nbsp; .-> t2_company_rag_retrieval;
	t15_reverify --> t15_route;
	t15_route -.-> human_review;
	t15_route -. &nbsp;reanalyze&nbsp; .-> t1_reanalyze;
	t15_route -. &nbsp;company_match&nbsp; .-> t2_company_rag_retrieval;
	t15_route -. &nbsp;retrieve_more&nbsp; .-> targeted_retrieval;
	t15_verify --> t15_route;
	t1_extract --> g2b_notice_lookup;
	t1_reanalyze --> t15_verify;
	t23_evaluate --> t4_report;
	t2_company_match --> t3_similar_projects;
	t2_company_rag_retrieval --> t2_company_match;
	t3_similar_projects --> t23_evaluate;
	t4_report --> t4_validate;
	t4_route -. &nbsp;end&nbsp; .-> __end__;
	t4_route -.-> final_review;
	t4_route -. &nbsp;regenerate&nbsp; .-> t4_report;
	t4_validate --> t4_route;
	targeted_retrieval --> t15_reverify;
	final_review --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- langgraph-graph:end -->
