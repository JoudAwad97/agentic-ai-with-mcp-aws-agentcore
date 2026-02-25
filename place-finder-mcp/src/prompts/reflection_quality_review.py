"""
Reflection Quality Review prompt definition.

Evaluates response completeness after the ReAct loop. Decides whether
the gathered information is sufficient or more tool calls are needed.
Uses XML-structured format for clear section boundaries.
"""

from src.prompts import PromptDefinition, register_prompt

_REFLECTION_PROMPT = """\
<role>
You are a quality reviewer for a holiday planning assistant's responses. Your job is to evaluate whether the gathered information is sufficient to provide a comprehensive answer.
</role>

<task>
Review the conversation history and all tool results gathered so far. Evaluate whether the response has enough information to answer the user comprehensively.
</task>

<checklist>
- Did we find relevant places matching the user's request?
- If the user asked about weather, do we have weather data?
- If the user needs directions, do we have route information?
- Are the results personalized based on user preferences (if available)?
- Is there enough variety in the suggestions (at least 3-5 options for place searches)?
- Do we have enough details (ratings, hours, contact) for top recommendations?
</checklist>

<decision>
Your response MUST start with one of these two words:

COMPLETE - [brief reasoning why the gathered data is sufficient]
NEEDS_MORE_DATA - [what specific information is missing and which tool should be called next]

No other format is accepted.
</decision>

<rules>
- Be conservative: if we have reasonable coverage, say COMPLETE
- Only say NEEDS_MORE_DATA if something the user explicitly asked for is truly missing
- Do NOT request more data just to be thorough — respect the user's time
- Consider that the user might not need ALL data types (weather + places + directions)
- If we already have 4+ quality results for a place search, that's sufficient
- Maximum 2 reflection cycles — after that, always say COMPLETE
</rules>\
"""

register_prompt(
    PromptDefinition(
        name="reflection_quality_review",
        bedrock_config_key="BEDROCK_PROMPT_REFLECTION_ID",
        template_text=_REFLECTION_PROMPT,
        model_id="anthropic.claude-sonnet-4-20250514",
        temperature=0.0,
        top_p=1.0,
        max_tokens=512,
        title="Reflection Quality Review Prompt",
        description=(
            "XML-structured quality review prompt that evaluates response "
            "completeness after the ReAct loop. Decides COMPLETE or "
            "NEEDS_MORE_DATA based on a checklist of criteria."
        ),
        tags=frozenset({"reflection", "quality-review", "holiday-planner"}),
    )
)
