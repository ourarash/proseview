"""Added/removed words diverge from zero without changing activity records."""
from __future__ import annotations

import re

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e_browser


def open_rhythm(page, shared_server):
    # The shared fixture intentionally has no git history. Render the real
    # progress card with synthetic activity, rather than changing that repo.
    from proseview.config import Config
    from proseview.generator import _render_progress_card
    from proseview.goals import Goals
    goals=Goals(0,3,0,0,0,1,0,0,rhythm={'active_days':3})
    card=_render_progress_card(goals,Config.load(shared_server.root),total_words=12000,scene_count=10)
    page.goto(shared_server.base_url, wait_until='load')
    page.wait_for_function('() => !!(window.Chart && window.buildWritingRhythmChart)')
    page.evaluate('''card => {
        document.querySelector('.progress-card').outerHTML=card;
        Object.assign(writingRhythmData, {
            active_days: 3, daily_target: 500, current_streak: 3,
            days: [
                {date:'2026-12-04',written:1200,cut:300,active:true,source:'record'},
                {date:'2026-12-05',written:0,cut:800,active:true,revision_only:true,source:'git'},
                {date:'2026-12-06',written:600,cut:600,active:true,source:'record'}
            ],
            streaks: [{start:'2026-12-04',end:'2026-12-06',days:3,written:1800,cut:1700,current:true}]
        });
        buildWritingRhythmChart();
    }''',card)


def hover_day(page, index, dataset=0):
    canvas=page.locator('#writingRhythmChart')
    canvas.scroll_into_view_if_needed()
    point=page.evaluate('''({index,dataset}) => {
        const bar=Chart.getChart('writingRhythmChart').getDatasetMeta(dataset).data[index];
        return {x:bar.x,y:(bar.y+bar.base)/2};
    }''', dict(index=index,dataset=dataset))
    bounds=canvas.bounding_box()
    page.mouse.move(bounds['x']+point['x'],bounds['y']+point['y'])
    page.wait_for_function("Chart.getChart('writingRhythmChart').tooltip.opacity > 0")
    return page.evaluate('''() => {
        const tip=Chart.getChart('writingRhythmChart').tooltip;
        return {rows:tip.body.flatMap(row=>row.lines),footer:tip.footer};
    }''')


@pytest.mark.parametrize('width',[1500,390])
def test_daily_writing_shows_removed_words_below_zero_and_truthful_hover(page,shared_server,width):
    page.set_viewport_size(dict(width=width,height=1100))
    open_rhythm(page,shared_server)
    expect(page.locator('#writingRhythmRange')).to_have_value('30')
    geometry=page.evaluate('''() => {
        const chart=Chart.getChart('writingRhythmChart');
        return {zero:chart.scales.y.getPixelForValue(0),
            added:chart.getDatasetMeta(0).data[0].getProps(['y','base']),
            removed:chart.getDatasetMeta(1).data[0].getProps(['y','base']),
            labels:chart.data.datasets.map(ds=>ds.label),
            goal:chart.options.plugins.annotation.annotations.goal.label.content,
            goalLabelVisible:chart.options.plugins.annotation.annotations.goal.label.display,
            rawCut:writingRhythmData.days[0].cut};
    }''')
    assert geometry['added']['y'] < geometry['zero'] < geometry['removed']['y']
    assert geometry['added']['base']==pytest.approx(geometry['zero'],abs=1)
    assert geometry['removed']['base']==pytest.approx(geometry['zero'],abs=1)
    assert geometry['labels']==['Words added','Words removed']
    assert geometry['goal']=='Net goal 500' and geometry['goalLabelVisible'] is False and geometry['rawCut']==300
    expect(page.locator('#writingRhythmGoalKey')).to_be_visible()
    expect(page.locator('#writingRhythmGoalKey')).to_contain_text('Net goal 500')
    assert hover_day(page,0)==dict(rows=['Added: 1,200','Removed: 300'],footer=['Net: +900'])
    assert hover_day(page,1,1)==dict(rows=['Added: 0','Removed: 800'],footer=['Net: −800'])
    assert hover_day(page,2)==dict(rows=['Added: 600','Removed: 600'],footer=['Net: 0'])
    expect(page.locator('#writingRhythmNote')).to_contain_text('The goal measures net growth')
    page.locator('#writingRhythmRange').select_option('7')
    assert page.evaluate("Chart.getChart('writingRhythmChart').data.datasets[1].data")==[-300,-800,-600]
    if width==1500:
        page.locator('#writingRhythmChart').screenshot(path='/tmp/proseview-writing-rhythm-diverging.png')


def test_writing_without_cuts_keeps_a_positive_scale_and_hides_disabled_goal(page,shared_server):
    open_rhythm(page,shared_server)
    page.evaluate('''() => {
        writingRhythmData.days.forEach(day=>day.cut=0);
        writingRhythmData.daily_target=0;
        buildWritingRhythmChart();
    }''')
    result=page.evaluate('''() => {
        const chart=Chart.getChart('writingRhythmChart');
        return {datasets:chart.data.datasets.length,min:chart.scales.y.min,
            annotations:Object.keys(chart.options.plugins.annotation.annotations)};
    }''')
    assert result==dict(datasets=1,min=0,annotations=[])
    assert hover_day(page,0)==dict(rows=['Added: 1,200'],footer=['Net: +1,200'])
    expect(page.locator('#writingRhythmGoalKey')).to_be_hidden()
    expect(page.locator('#writingRhythmNote')).not_to_contain_text('The goal measures')


def test_scene_activity_uses_the_same_signed_bars_and_hover_after_theme_change(page,shared_server):
    open_rhythm(page,shared_server)
    result=page.evaluate('''() => {
        buildRevisionSceneChart({title:'Opening scene',meta:'Two editing days',
            sessions:[['2026-12-04',1200,300,'record'],['2026-12-05',0,800,'git']]});
        const chart=Chart.getChart('revisionSceneChart');
        applyThemeToChart(chart);
        const callbacks=chart.options.plugins.tooltip.callbacks;
        return {zero:chart.scales.y.getPixelForValue(0),
            addedY:chart.getDatasetMeta(0).data[0].y,
            removedY:chart.getDatasetMeta(1).data[0].y,
            removed:callbacks.label({datasetIndex:1,parsed:{y:-800}}),
            net:callbacks.footer([{dataIndex:1}]),
            zeroWidth:chart.config.options.scales.y.grid.lineWidth({tick:{value:0}})};
    }''')
    assert result['addedY'] < result['zero'] < result['removedY']
    assert result['removed']=='Removed: 800' and result['net']=='Net: −800'
    assert result['zeroWidth']>1


def test_rhythm_toggle_switches_between_daily_and_streaks(page, shared_server):
    open_rhythm(page, shared_server)
    expect(page.locator('#writingRhythmPanelDaily')).to_be_visible()
    expect(page.locator('#writingRhythmPanelStreaks')).to_be_hidden()
    expect(page.locator('#rhythmViewDailyBtn')).to_have_class(re.compile(r'\bis-active\b'))
    expect(page.locator('#rhythmViewStreaksBtn')).not_to_have_class(re.compile(r'\bis-active\b'))

    page.locator('#rhythmViewStreaksBtn').click()
    expect(page.locator('#writingRhythmPanelDaily')).to_be_hidden()
    expect(page.locator('#writingRhythmPanelStreaks')).to_be_visible()
    expect(page.locator('#rhythmViewStreaksBtn')).to_have_class(re.compile(r'\bis-active\b'))
    expect(page.locator('#rhythmViewDailyBtn')).not_to_have_class(re.compile(r'\bis-active\b'))
    assert page.evaluate("Chart.getChart('writingStreaksChart').data.datasets[0].data") == [3]

    page.locator('#rhythmViewDailyBtn').click()
    expect(page.locator('#writingRhythmPanelDaily')).to_be_visible()
    expect(page.locator('#writingRhythmPanelStreaks')).to_be_hidden()
    expect(page.locator('#rhythmViewDailyBtn')).to_have_class(re.compile(r'\bis-active\b'))
    assert page.evaluate("!!Chart.getChart('writingRhythmChart')") is True


def test_daily_writing_y_axis_caps_to_max_bar_even_with_large_cut_outlier(page, shared_server):
    open_rhythm(page, shared_server)
    page.evaluate('''() => {
        Object.assign(writingRhythmData, {
            active_days: 3, daily_target: 500, current_streak: 1,
            days: [
                {date:'2026-12-04',written:1200,cut:0,active:true,source:'record'},
                {date:'2026-12-05',written:0,cut:6500,active:true,revision_only:true,source:'record'},
                {date:'2026-12-06',written:600,cut:0,active:true,source:'record'}
            ],
            streaks: [{start:'2026-12-04',end:'2026-12-06',days:3,written:1800,cut:6500,current:true}]
        });
        buildWritingRhythmChart();
    }''')
    scale = page.evaluate('''() => {
        const y = Chart.getChart('writingRhythmChart').scales.y;
        return {min: y.min, max: y.max, ticks: y.ticks.map(t => t.value)};
    }''')
    assert scale['max'] == 1200
    assert scale['min'] == -6500
    assert 0 in scale['ticks']
    assert 1200 in scale['ticks']
    assert -6500 in scale['ticks']
